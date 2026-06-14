"""Durable normalization job orchestration."""

from datetime import UTC, datetime, timedelta
from typing import Protocol

import structlog

from app.core.config import Settings
from app.models.advertisement_generation import AdvertisementGenerationJob
from app.models.image_processing import ImageProcessingState
from app.models.normalization import NormalizationJob, NormalizationState
from app.schemas.normalization import NormalizationInput
from app.services.llm_normalizer import NormalizerClient, OpenRouterNormalizerClient
from app.services.vlm import TransientVLMError
from app.services.vlm_attributes import parse_vlm_attributes

logger = structlog.get_logger(__name__)


class NormalizationDispatcher(Protocol):
    """
    Define the transport contract for dispatching normalization jobs.

    Implementations receive the primary key of an already persisted job and
    notify a background worker that the job is ready to process. Persistence is
    intentionally completed before dispatch so transport failures cannot lose
    normalization work.

    """

    async def dispatch(self, job_id: int) -> None:
        """
        Dispatch a persisted normalization job.

        Args:
            job_id: Primary key of the normalization job to dispatch.

        """
        ...


class AdvertisementGenerationJobCreator(Protocol):
    async def create_job(self, real_estate_id: int) -> AdvertisementGenerationJob | None: ...


class NormalizationService:
    """
    Coordinate the durable lifecycle of description-normalization jobs.

    The service creates one normalization job for each eligible successful
    image-processing job, optionally dispatches it to a background worker, and
    executes claimed jobs through a configured normalization client. Provider
    results, retry state, terminal errors, and completion timestamps are
    persisted through the normalization-job repository.

    Normalization is deliberately isolated from image processing. A
    normalization failure does not change the successful state of the source
    image-processing job.

    Attributes:
        _image_jobs_repo: Repository used to load source image-processing jobs.
        _jobs_repo: Repository used to create, claim, and update normalization
            jobs.
        settings: Application settings containing model, prompt, and retry
            configuration.
        _client: Client used to convert source descriptions into validated
            normalized attributes.
        _dispatcher: Optional transport used to notify a background worker
            after a job is persisted.

    """

    def __init__(
        self,
        image_jobs_repo,
        jobs_repo,
        settings: Settings,
        normalizer_client: NormalizerClient | None = None,
        dispatcher: NormalizationDispatcher | None = None,
        advertisement_generation_service: AdvertisementGenerationJobCreator | None = None,
    ) -> None:
        """
        Initialize the normalization service.

        Args:
            image_jobs_repo: Repository used to load source image-processing
                jobs.
            jobs_repo: Repository used to persist and coordinate normalization
                jobs.
            settings: Application settings containing OpenRouter normalization
                and retry configuration.
            normalizer_client: Optional normalization client implementation.
                When omitted, an ``OpenRouterNormalizerClient`` is created from
                ``settings``.
            dispatcher: Optional background-job dispatcher. Dispatch errors are
                logged while the durable normalization job remains queued for
                reconciliation.
            advertisement_generation_service: Optional next-stage service used
                to create final advertisement work after normalization succeeds.

        """
        self._image_jobs_repo = image_jobs_repo
        self._jobs_repo = jobs_repo
        self.settings = settings
        self._client = normalizer_client or OpenRouterNormalizerClient(settings)
        self._dispatcher = dispatcher
        self._advertisement_generation_service = advertisement_generation_service

    async def create_job(self, image_job_id: int) -> NormalizationJob | None:
        """
        Create and optionally dispatch normalization work for a source job.

        Creation is idempotent: if a normalization job already exists for the
        source image-processing job, that existing job is returned. A new job
        is eligible only when the source job succeeded and contains a non-empty
        description. The configured provider, model, prompt, and maximum
        attempts are copied into the new job for auditability.

        Args:
            image_job_id: Primary key of the source image-processing job.

        Returns:
            The existing or newly persisted normalization job, or ``None`` when
            the source job is missing, unsuccessful, or has no description.

        Raises:
            SQLAlchemyError: If persistence of the normalization job fails.

        """
        existing_job = await self._jobs_repo.get_for_image_processing_job(image_job_id)
        if existing_job is not None:
            return existing_job
        image_job = await self._image_jobs_repo.get(image_job_id)
        if image_job is None or image_job.state != ImageProcessingState.SUCCEEDED.value or not image_job.description:
            return None
        now = datetime.now(UTC)
        job = await self._jobs_repo.add(
            NormalizationJob(
                image_processing_job_id=image_job.id,
                state=NormalizationState.QUEUED.value,
                provider="openrouter",
                model=self.settings.openrouter_llm_model,
                prompt=self.settings.llm_normalization_prompt,
                attempt_count=0,
                max_attempts=self.settings.normalization_max_attempts,
                next_attempt_at=now,
                created_at=now,
                updated_at=now,
            )
        )
        if self._dispatcher is not None:
            try:
                await self._dispatcher.dispatch(job.id)
            except Exception as exc:
                logger.exception(
                    "normalization_dispatch_failed",
                    job_id=job.id,
                    image_processing_job_id=image_job_id,
                    error_type=type(exc).__name__,
                )
        return job

    async def get_job(self, job_id: int) -> NormalizationJob | None:
        """
        Return a normalization job by primary key.

        Args:
            job_id: Primary key of the normalization job.

        Returns:
            The matching normalization job, or ``None`` when it does not exist.

        """
        return await self._jobs_repo.get(job_id)

    async def process_job(self, job_id: int) -> NormalizationJob | None:
        """
        Claim and execute one due normalization job.

        The repository atomically claims an eligible queued job before the
        provider is called. Successful responses store validated attributes and
        the raw provider response. Transient provider failures are returned to
        the queue with exponential backoff while attempts remain. All other
        failures, and transient failures on the final attempt, produce a
        terminal failed job.

        Args:
            job_id: Primary key of the normalization job to process.

        Returns:
            The persisted job after success, retry scheduling, or terminal
            failure. Returns ``None`` when the job is missing, not due, already
            claimed, or has exhausted its attempts.

        Raises:
            SQLAlchemyError: If a state transition cannot be persisted.

        """
        job = await self._jobs_repo.claim_due(job_id, datetime.now(UTC))
        if job is None:
            return None
        try:
            description = job.image_processing_job.description
            normalization_input = NormalizationInput(
                description=description,
                attributes=parse_vlm_attributes(description),
            )
            attributes, raw_response = await self._client.normalize(normalization_input)
        except TransientVLMError as exc:
            if job.attempt_count < job.max_attempts:
                now = datetime.now(UTC)
                delay = min(
                    self.settings.normalization_retry_initial_delay_seconds * (3 ** (job.attempt_count - 1)),
                    self.settings.normalization_retry_max_delay_seconds,
                )
                job.state = NormalizationState.QUEUED.value
                job.error_message = str(exc)
                job.next_attempt_at = now + timedelta(seconds=delay)
                job.updated_at = now
                return await self._jobs_repo.save(job)
            return await self._mark_failed(job, str(exc))
        except Exception as exc:
            return await self._mark_failed(job, str(exc))

        now = datetime.now(UTC)
        job.state = NormalizationState.SUCCEEDED.value
        job.attributes = attributes.model_dump(mode="json")
        job.raw_response = raw_response
        job.error_message = None
        job.completed_at = now
        job.updated_at = now
        job = await self._jobs_repo.save(job)
        if self._advertisement_generation_service is not None:
            real_estate_id = await self._jobs_repo.get_real_estate_id(job)
            if real_estate_id is not None:
                try:
                    await self._advertisement_generation_service.create_job(real_estate_id)
                except Exception as exc:
                    logger.exception(
                        "advertisement_generation_handoff_failed",
                        normalization_job_id=job.id,
                        real_estate_id=real_estate_id,
                        error_type=type(exc).__name__,
                    )
        return job

    async def _mark_failed(self, job: NormalizationJob, error: str) -> NormalizationJob:
        """
        Persist a terminal normalization failure.

        Args:
            job: Claimed normalization job to mark as failed.
            error: Human-readable provider or validation error to persist.

        Returns:
            The committed failed normalization job.

        Raises:
            SQLAlchemyError: If the failed state cannot be persisted.

        """
        now = datetime.now(UTC)
        job.state = NormalizationState.FAILED.value
        job.error_message = error
        job.completed_at = now
        job.updated_at = now
        return await self._jobs_repo.save(job)
