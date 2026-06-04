"""Image description job orchestration."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.models.image_processing import ImageProcessingJob, ImageProcessingState
from app.models.upload import Upload
from app.services.vlm import OpenRouterVLMClient, VLMClient


class InvalidImageProcessingTransitionError(ValueError):
    """Raised when an image processing job moves from an unexpected state."""


class ImageProcessingService:
    """
    Service for creating, listing, and executing image processing jobs.

    The service owns the lifecycle of ``ImageProcessingJob`` records and keeps
    state transitions explicit. It creates queued jobs for uploads, processes
    jobs by calling a VLM client, and records successful descriptions or failure
    messages in the database.

    Attributes:
        db (AsyncSession): SQLAlchemy session used to load uploads and persist image
            processing job records.
        settings (Settings): Application settings used for provider, model, and
            prompt values.
        vlm_client (VLMClient): Client used to generate descriptions from stored
            upload files.

    """

    def __init__(
        self,
        db: AsyncSession,
        settings: Settings,
        vlm_client: VLMClient | None = None,
    ) -> None:
        """
        Initialize the image processing service.

        Args:
            db (AsyncSession): SQLAlchemy session used for all upload and job
                persistence operations.
            settings (Settings): Application settings containing OpenRouter and
                prompt configuration.
            vlm_client (VLMClient | None): Optional VLM client implementation.
                When omitted, an ``OpenRouterVLMClient`` is created from the
                provided settings.

        """
        self._db = db
        self._settings = settings
        self._vlm_client = vlm_client or OpenRouterVLMClient(settings=settings)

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
        upload = await self._db.get(Upload, upload_id)
        if upload is None:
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
        )
        self._db.add(job)
        await self._db.commit()
        await self._db.refresh(job)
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
        return await self._db.get(ImageProcessingJob, job_id)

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
        upload = await self._db.get(Upload, upload_id)
        if upload is None:
            return None

        jobs = await self._db.scalars(
            select(ImageProcessingJob)
            .where(ImageProcessingJob.upload_id == upload_id)
            .order_by(ImageProcessingJob.created_at.desc(), ImageProcessingJob.id.desc())
        )
        return list(jobs)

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
        job = await self._get_job_with_upload(job_id)
        if job is None:
            return None

        await self.mark_processing(job)
        try:
            description, raw_response = await self._vlm_client.describe_image(
                image_path=Path(job.upload.file_path),
                content_type=job.upload.content_type,
            )
        except Exception as exc:
            await self.mark_failed(job=job, error_message=str(exc))
            return job

        await self.mark_succeeded(
            job=job,
            description=description,
            raw_response=raw_response,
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
        await self._db.commit()
        await self._db.refresh(job)
        return job

    async def mark_succeeded(
        self,
        job: ImageProcessingJob,
        description: str,
        raw_response: Any,
    ) -> ImageProcessingJob:
        """
        Mark a processing job as succeeded.

        Args:
            job (ImageProcessingJob): Job instance that must currently be in the
                ``processing`` state.
            description (str): Description text generated by the VLM provider.
            raw_response (Any): Provider-specific response payload to store for
                auditing or debugging.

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
        await self._db.commit()
        await self._db.refresh(job)
        return job

    async def mark_failed(
        self,
        job: ImageProcessingJob,
        error_message: str,
    ) -> ImageProcessingJob:
        """
        Mark a processing job as failed.

        Args:
            job (ImageProcessingJob): Job instance that must currently be in the
                ``processing`` state.
            error_message (str): Human-readable failure message to persist on
                the job.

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
        await self._db.commit()
        await self._db.refresh(job)
        return job

    async def _get_job_with_upload(self, job_id: int) -> ImageProcessingJob | None:
        return await self._db.get(
            ImageProcessingJob,
            job_id,
            options=(selectinload(ImageProcessingJob.upload),),
        )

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
