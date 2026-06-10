"""Image description job orchestration."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol

import structlog

from app.core.config import Settings
from app.models.image_processing import ImageProcessingJob, ImageProcessingState
from app.models.normalization import NormalizationJob
from app.repositories.image_processing import AbstractImageProcessingJobRepository
from app.repositories.uploads import AbstractUploadRepository
from app.services.vlm import JSONObject, OpenRouterVLMClient, TransientVLMError, VLMClient

logger = structlog.get_logger(__name__)


class InvalidImageProcessingTransitionError(ValueError):
    """Raised when an image processing job moves from an unexpected state."""


class ImageProcessingDispatcher(Protocol):
    """Dispatch image processing jobs to a background worker."""

    async def dispatch(self, job_id: int) -> None:
        """Dispatch a persisted image processing job."""


class NormalizationJobCreator(Protocol):
    """Create normalization work after image processing succeeds."""

    async def create_job(self, image_job_id: int) -> NormalizationJob | None:
        """Create or return normalization work for an image-processing job."""


class ImageProcessingService:
    """
    Service for creating, listing, and executing image processing jobs.

    The service owns the lifecycle of ``ImageProcessingJob`` records and keeps
    state transitions explicit. It creates queued jobs for uploads, processes
    jobs by calling a VLM client, and records successful descriptions or failure
    messages in the database.

    Attributes:
        uploads_repo (AbstractUploadRepository): Persistence boundary used to load
            upload records.
        jobs_repo (AbstractImageProcessingJobRepository): Persistence boundary used
            to create, load, list, and update image processing jobs.
        settings (Settings): Application settings used for provider, model, and
            prompt values.
        vlm_client (VLMClient): Client used to generate descriptions from stored
            upload files.

    """

    def __init__(
        self,
        uploads_repo: AbstractUploadRepository,
        jobs_repo: AbstractImageProcessingJobRepository,
        settings: Settings,
        vlm_client: VLMClient | None = None,
        dispatcher: ImageProcessingDispatcher | None = None,
        normalization_service: NormalizationJobCreator | None = None,
    ) -> None:
        """
        Initialize the image processing service.

        Args:
            uploads_repo (AbstractUploadRepository): Repository used to load uploads.
            jobs_repo (AbstractImageProcessingJobRepository): Repository used for
                image processing jobs.
            settings (Settings): Application settings containing OpenRouter and
                prompt configuration.
            vlm_client (VLMClient | None): Optional VLM client implementation.
                When omitted, an ``OpenRouterVLMClient`` is created from the
                provided settings.
            dispatcher (ImageProcessingDispatcher | None): Optional background
                job dispatcher. Dispatch failures leave the durable job queued.
            normalization_service (NormalizationJobCreator | None): Optional
                next-stage service used to create normalization work after
                image processing succeeds.

        """
        self._uploads_repo = uploads_repo
        self._jobs_repo = jobs_repo
        self._settings = settings
        self._vlm_client = vlm_client or OpenRouterVLMClient(settings=settings)
        self._dispatcher = dispatcher
        self._normalization_service = normalization_service

    async def create_job(self, upload_id: int) -> ImageProcessingJob | None:
        """
        Create a queued image processing job for an upload.

        Args:
            upload_id (int): Primary key of the ``Upload`` record that should be
                processed.

        Returns:
            ImageProcessingJob | None: The committed and refreshed queued job, or
            ``None`` when no upload exists for ``upload_id``.

        Raises:
            SQLAlchemyError: If the database transaction fails while adding,
                committing, or refreshing the new job.

        """
        upload = await self._uploads_repo.get(upload_id)
        if upload is None:
            logger.warning("image_processing_upload_not_found", upload_id=upload_id)
            return None

        now = datetime.now(UTC)
        job = ImageProcessingJob(
            upload_id=upload.id,
            state=ImageProcessingState.QUEUED.value,
            provider="openrouter",
            model=self._settings.openrouter_vlm_model,
            prompt=self._settings.vlm_description_prompt,
            created_at=now,
            updated_at=now,
            attempt_count=0,
            max_attempts=self._settings.image_processing_max_attempts,
            next_attempt_at=now,
        )
        job = await self._jobs_repo.add(job)
        logger.info("image_processing_created", job_id=job.id, upload_id=upload.id)
        if self._dispatcher is not None:
            try:
                await self._dispatcher.dispatch(job.id)
                logger.info("image_processing_dispatched", job_id=job.id, upload_id=upload.id)
            except Exception as exc:
                logger.exception(
                    "image_processing_dispatch_failed",
                    job_id=job.id,
                    upload_id=upload.id,
                    error_type=type(exc).__name__,
                )
        return job

    async def get_job(self, job_id: int) -> ImageProcessingJob | None:
        """
        Return a single image processing job by primary key.

        Args:
            job_id (int): Primary key of the ``ImageProcessingJob`` record to
                load.

        Returns:
            ImageProcessingJob | None: The matching job when it exists,
            otherwise ``None``.

        """
        return await self._jobs_repo.get(job_id)

    async def list_jobs_for_upload(self, upload_id: int) -> list[ImageProcessingJob] | None:
        """
        List processing jobs for a specific upload.

        Jobs are returned newest first, ordered by creation timestamp and then
        primary key to keep results deterministic when timestamps match.

        Args:
            upload_id (int): Primary key of the ``Upload`` record whose jobs
                should be listed.

        Returns:
            list[ImageProcessingJob] | None: Ordered list of jobs for the upload,
            or ``None`` when no upload exists for ``upload_id``.

        """
        upload = await self._uploads_repo.get(upload_id)
        if upload is None:
            return None

        return await self._jobs_repo.list_for_upload(upload_id)

    async def process_job(self, job_id: int) -> ImageProcessingJob | None:
        """
        Run a queued image processing job through the configured VLM client.

        The job is first moved to ``processing``. If the VLM client returns a
        description, the job is marked ``succeeded`` with the description and raw
        response. If any exception is raised while describing the image, the job
        is marked ``failed`` with the exception message and returned.

        Args:
            job_id (int): Primary key of the job to process.

        Returns:
            ImageProcessingJob | None: The updated job after processing, or
            ``None`` when no job exists for ``job_id``.

        Raises:
            InvalidImageProcessingTransitionError: If the job is not currently
                queued when processing starts, or if a later state transition is
                attempted from an unexpected state.
            SQLAlchemyError: If a database transaction fails while updating job
                state or result fields.

        """
        job = await self._jobs_repo.claim_due(job_id, datetime.now(UTC))
        if job is None:
            logger.warning("image_processing_unavailable", job_id=job_id)
            return None

        with structlog.contextvars.bound_contextvars(job_id=job.id, upload_id=job.upload_id):
            logger.info(
                "image_processing_started",
                job_id=job.id,
                upload_id=job.upload_id,
                attempt_count=job.attempt_count,
            )
            try:
                description, raw_response = await self._vlm_client.describe_image(
                    image_path=Path(job.upload.file_path),
                    content_type=job.upload.content_type,
                )
            except TransientVLMError as exc:
                if job.attempt_count < job.max_attempts:
                    await self.mark_for_retry(job=job, error_message=str(exc))
                    return job
                await self.mark_failed(job=job, error_message=str(exc), error_type=type(exc).__name__)
                return job
            except Exception as exc:
                await self.mark_failed(job=job, error_message=str(exc), error_type=type(exc).__name__)
                return job

            await self.mark_succeeded(
                job=job,
                description=description,
                raw_response=raw_response,
            )
            if self._normalization_service is not None:
                try:
                    await self._normalization_service.create_job(job.id)
                except Exception as exc:
                    logger.exception(
                        "normalization_handoff_failed",
                        job_id=job.id,
                        upload_id=job.upload_id,
                        error_type=type(exc).__name__,
                    )
        return job

    async def mark_for_retry(
        self,
        job: ImageProcessingJob,
        error_message: str,
    ) -> ImageProcessingJob:
        """Return a processing job to the queue after a transient failure."""
        self._ensure_transition(job, ImageProcessingState.PROCESSING)
        now = datetime.now(UTC)
        delay = min(
            self._settings.image_processing_retry_initial_delay_seconds * (3 ** (job.attempt_count - 1)),
            self._settings.image_processing_retry_max_delay_seconds,
        )
        job.state = ImageProcessingState.QUEUED.value
        job.error_message = error_message
        job.next_attempt_at = now + timedelta(seconds=delay)
        job.completed_at = None
        job.updated_at = now
        job = await self._jobs_repo.save(job)
        logger.warning(
            "image_processing_retry_scheduled",
            job_id=job.id,
            upload_id=job.upload_id,
            attempt_count=job.attempt_count,
            max_attempts=job.max_attempts,
            delay_seconds=delay,
        )
        return job

    async def mark_processing(self, job: ImageProcessingJob) -> ImageProcessingJob:
        """
        Mark a queued job as currently processing.

        Args:
            job (ImageProcessingJob): Job instance that must currently be in the
                ``queued`` state.

        Returns:
            ImageProcessingJob: The committed and refreshed job with
            ``processing`` state and ``started_at`` set.

        Raises:
            InvalidImageProcessingTransitionError: If ``job`` is not currently
                queued.
            SQLAlchemyError: If the database transaction fails while committing
                or refreshing the job.

        """
        self._ensure_transition(job, ImageProcessingState.QUEUED)
        now = datetime.now(UTC)
        job.state = ImageProcessingState.PROCESSING.value
        job.started_at = now
        job.updated_at = now
        return await self._jobs_repo.save(job)

    async def mark_succeeded(
        self,
        job: ImageProcessingJob,
        description: str,
        raw_response: JSONObject,
    ) -> ImageProcessingJob:
        """
        Mark a processing job as succeeded.

        Args:
            job (ImageProcessingJob): Job instance that must currently be in the
                ``processing`` state.
            description (str): Description text generated by the VLM provider.
            raw_response (JSONObject): JSON-serializable provider response
                payload to store for auditing or debugging.

        Returns:
            ImageProcessingJob: The committed and refreshed job with
            ``succeeded`` state, result fields populated, and ``completed_at``
            set.

        Raises:
            InvalidImageProcessingTransitionError: If ``job`` is not currently
                processing.
            SQLAlchemyError: If the database transaction fails while committing
                or refreshing the job.

        """
        self._ensure_transition(job, ImageProcessingState.PROCESSING)
        now = datetime.now(UTC)
        job.state = ImageProcessingState.SUCCEEDED.value
        job.description = description
        job.raw_response = raw_response
        job.error_message = None
        job.completed_at = now
        job.updated_at = now
        job = await self._jobs_repo.save(job)
        logger.info("image_processing_succeeded", job_id=job.id, upload_id=job.upload_id)
        return job

    async def mark_failed(
        self,
        job: ImageProcessingJob,
        error_message: str,
        error_type: str = "UnknownError",
    ) -> ImageProcessingJob:
        """
        Mark a processing job as failed.

        Args:
            job (ImageProcessingJob): Job instance that must currently be in the
                ``processing`` state.
            error_message (str): Human-readable failure message to persist on
                the job.
            error_type (str): Exception class name safe to include in logs.

        Returns:
            ImageProcessingJob: The committed and refreshed job with ``failed``
            state, stored error message, and ``completed_at`` set.

        Raises:
            InvalidImageProcessingTransitionError: If ``job`` is not currently
                processing.
            SQLAlchemyError: If the database transaction fails while committing
                or refreshing the job.

        """
        self._ensure_transition(job, ImageProcessingState.PROCESSING)
        now = datetime.now(UTC)
        job.state = ImageProcessingState.FAILED.value
        job.error_message = error_message
        job.completed_at = now
        job.updated_at = now
        job = await self._jobs_repo.save(job)
        logger.error(
            "image_processing_failed",
            job_id=job.id,
            upload_id=job.upload_id,
            attempt_count=job.attempt_count,
            max_attempts=job.max_attempts,
            error_type=error_type,
        )
        return job

    async def _get_job_with_upload(self, job_id: int) -> ImageProcessingJob | None:
        return await self._jobs_repo.get_with_upload(job_id)

    def _ensure_transition(
        self,
        job: ImageProcessingJob,
        expected_state: ImageProcessingState,
    ) -> None:
        """
        Validate that a job is currently in the expected state.

        Args:
            job (ImageProcessingJob): Job instance whose current state should be
                checked.
            expected_state (ImageProcessingState): State required before the
                caller performs a transition.

        Raises:
            InvalidImageProcessingTransitionError: If ``job.state`` does not
                match ``expected_state``.

        """
        if job.state != expected_state.value:
            error_message = f"Cannot transition image processing job {job.id} from {job.state}"
            raise InvalidImageProcessingTransitionError(error_message)
