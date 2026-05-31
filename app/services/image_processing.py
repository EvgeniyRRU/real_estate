"""Image description job orchestration and VLM client integration."""

import base64
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.image_processing import ImageProcessingJob, ImageProcessingState
from app.models.upload import Upload


class InvalidImageProcessingTransitionError(ValueError):
    """Raised when an image processing job moves from an unexpected state."""

    pass


class VLMClient(Protocol):
    """Protocol for clients that can generate descriptions for image files."""

    def describe_image(self, image_path: Path, content_type: str) -> tuple[str, Any]:
        """Generate a text description for an image file.

        Args:
            image_path (Path): Filesystem path to the image bytes that should be
                described.
            content_type (str): MIME content type for the image, used when
                sending the file to the provider.

        Returns:
            tuple[str, Any]: A two-item tuple containing the generated
            description text and the provider-specific raw response payload.
        """
        pass


class OpenRouterVLMClient:
    """OpenRouter-backed client for describing images with a VLM.

    The client reads image bytes from disk, encodes them as a data URL, and
    sends them to the configured OpenRouter chat completions endpoint using the
    model and prompt from application settings.

    Attributes:
        settings (Settings): Application settings containing OpenRouter
            credentials, endpoint, model, and prompt configuration.
        http_client (Any): HTTP client object with a ``post`` method compatible
            with ``httpx.Client.post``.
    """

    def __init__(self, settings: Settings, http_client: Any | None = None) -> None:
        """Initialize the OpenRouter VLM client.

        Args:
            settings (Settings): Application settings used to configure
                OpenRouter authentication, base URL, model, and prompt.
            http_client (Any | None): Optional HTTP client to use for requests.
                When omitted, a new synchronous ``httpx.Client`` is created.
        """
        self.settings = settings
        self.http_client = http_client or httpx.Client()

    def describe_image(self, image_path: Path, content_type: str) -> tuple[str, Any]:
        """Generate an image description through OpenRouter.

        Args:
            image_path (Path): Filesystem path to the image bytes that should be
                read, base64-encoded, and sent to OpenRouter.
            content_type (str): MIME content type included in the generated data
                URL for the image payload.

        Returns:
            tuple[str, Any]: A two-item tuple containing the generated
            description text and the full decoded OpenRouter JSON response.

        Raises:
            ValueError: If ``OPENROUTER_API_KEY`` is not configured or the
                OpenRouter response does not contain a non-empty description.
            OSError: If the image file cannot be read from ``image_path``.
            httpx.HTTPStatusError: If OpenRouter returns an unsuccessful HTTP
                response status.
            httpx.HTTPError: If the request fails before a valid HTTP response is
                received.
            KeyError: If the response JSON does not match the expected chat
                completions response shape.
        """
        if not self.settings.openrouter_api_key:
            raise ValueError("OPENROUTER_API_KEY is required to process images")

        image_bytes = image_path.read_bytes()
        encoded_image = base64.b64encode(image_bytes).decode("ascii")
        data_url = f"data:{content_type};base64,{encoded_image}"
        response = self.http_client.post(
            f"{self.settings.openrouter_base_url.rstrip('/')}/chat/completions",
            headers={
                "Authorization": f"Bearer {self.settings.openrouter_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.settings.openrouter_vlm_model,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": self.settings.vlm_description_prompt,
                            },
                            {
                                "type": "image_url",
                                "image_url": {"url": data_url},
                            },
                        ],
                    },
                ],
            },
            timeout=60.0,
        )
        response.raise_for_status()
        raw_response = response.json()
        description = raw_response["choices"][0]["message"]["content"]
        if not isinstance(description, str) or not description:
            raise ValueError("OpenRouter response did not include a description")

        return description, raw_response


class ImageProcessingService:
    """Service for creating, listing, and executing image processing jobs.

    The service owns the lifecycle of ``ImageProcessingJob`` records and keeps
    state transitions explicit. It creates queued jobs for uploads, processes
    jobs by calling a VLM client, and records successful descriptions or failure
    messages in the database.

    Attributes:
        db (Session): SQLAlchemy session used to load uploads and persist image
            processing job records.
        settings (Settings): Application settings used for provider, model, and
            prompt values.
        vlm_client (VLMClient): Client used to generate descriptions from stored
            upload files.
    """

    def __init__(
        self,
        db: Session,
        settings: Settings,
        vlm_client: VLMClient | None = None,
    ) -> None:
        """Initialize the image processing service.

        Args:
            db (Session): SQLAlchemy session used for all upload and job
                persistence operations.
            settings (Settings): Application settings containing OpenRouter and
                prompt configuration.
            vlm_client (VLMClient | None): Optional VLM client implementation.
                When omitted, an ``OpenRouterVLMClient`` is created from the
                provided settings.
        """
        self.db = db
        self.settings = settings
        self.vlm_client = vlm_client or OpenRouterVLMClient(settings=settings)

    def create_job(self, upload_id: int) -> ImageProcessingJob | None:
        """Create a queued image processing job for an upload.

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
        upload = self.db.get(Upload, upload_id)
        if upload is None:
            return None

        now = datetime.now(timezone.utc)
        job = ImageProcessingJob(
            upload_id=upload.id,
            state=ImageProcessingState.QUEUED.value,
            provider="openrouter",
            model=self.settings.openrouter_vlm_model,
            prompt=self.settings.vlm_description_prompt,
            created_at=now,
            updated_at=now,
        )
        self.db.add(job)
        self.db.commit()
        self.db.refresh(job)
        return job

    def get_job(self, job_id: int) -> ImageProcessingJob | None:
        """Return a single image processing job by primary key.

        Args:
            job_id (int): Primary key of the ``ImageProcessingJob`` record to
                load.

        Returns:
            ImageProcessingJob | None: The matching job when it exists,
            otherwise ``None``.
        """
        return self.db.get(ImageProcessingJob, job_id)

    def list_jobs_for_upload(self, upload_id: int) -> list[ImageProcessingJob] | None:
        """List processing jobs for a specific upload.

        Jobs are returned newest first, ordered by creation timestamp and then
        primary key to keep results deterministic when timestamps match.

        Args:
            upload_id (int): Primary key of the ``Upload`` record whose jobs
                should be listed.

        Returns:
            list[ImageProcessingJob] | None: Ordered list of jobs for the upload,
            or ``None`` when no upload exists for ``upload_id``.
        """
        upload = self.db.get(Upload, upload_id)
        if upload is None:
            return None

        return list(
            self.db.scalars(
                select(ImageProcessingJob)
                .where(ImageProcessingJob.upload_id == upload_id)
                .order_by(ImageProcessingJob.created_at.desc(), ImageProcessingJob.id.desc())
            )
        )

    def process_job(self, job_id: int) -> ImageProcessingJob | None:
        """Run a queued image processing job through the configured VLM client.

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
        job = self.get_job(job_id)
        if job is None:
            return None

        self.mark_processing(job)
        try:
            description, raw_response = self.vlm_client.describe_image(
                image_path=Path(job.upload.file_path),
                content_type=job.upload.content_type,
            )
        except Exception as exc:
            self.mark_failed(job=job, error_message=str(exc))
            return job

        self.mark_succeeded(
            job=job,
            description=description,
            raw_response=raw_response,
        )
        return job

    def mark_processing(self, job: ImageProcessingJob) -> ImageProcessingJob:
        """Mark a queued job as currently processing.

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
        now = datetime.now(timezone.utc)
        job.state = ImageProcessingState.PROCESSING.value
        job.started_at = now
        job.updated_at = now
        self.db.commit()
        self.db.refresh(job)
        return job

    def mark_succeeded(
        self,
        job: ImageProcessingJob,
        description: str,
        raw_response: Any,
    ) -> ImageProcessingJob:
        """Mark a processing job as succeeded.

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
        now = datetime.now(timezone.utc)
        job.state = ImageProcessingState.SUCCEEDED.value
        job.description = description
        job.raw_response = raw_response
        job.error_message = None
        job.completed_at = now
        job.updated_at = now
        self.db.commit()
        self.db.refresh(job)
        return job

    def mark_failed(
        self,
        job: ImageProcessingJob,
        error_message: str,
    ) -> ImageProcessingJob:
        """Mark a processing job as failed.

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
        now = datetime.now(timezone.utc)
        job.state = ImageProcessingState.FAILED.value
        job.error_message = error_message
        job.completed_at = now
        job.updated_at = now
        self.db.commit()
        self.db.refresh(job)
        return job

    def _ensure_transition(
        self,
        job: ImageProcessingJob,
        expected_state: ImageProcessingState,
    ) -> None:
        """Validate that a job is currently in the expected state.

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
            raise InvalidImageProcessingTransitionError(
                f"Cannot transition image processing job {job.id} from {job.state}"
            )
