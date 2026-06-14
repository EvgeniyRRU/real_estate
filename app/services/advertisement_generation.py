"""Durable final-advertisement generation job orchestration."""

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Protocol

import structlog

from app.core.config import Settings
from app.models.advertisement_generation import AdvertisementGenerationJob, AdvertisementGenerationState
from app.schemas.advertisement_generation import AdvertisementGenerationInput, AdvertisementPhotoAttributes
from app.schemas.normalization import NormalizedImageAttributes
from app.services.advertisement_llm import AdvertisementClient, OpenRouterAdvertisementClient
from app.services.vlm import TransientVLMError

logger = structlog.get_logger(__name__)


class AdvertisementGenerationUnavailableError(ValueError):
    """Raised when the latest real-estate photo snapshot cannot generate an advertisement."""


class AdvertisementGenerationDispatcher(Protocol):
    """
    Define the transport contract for dispatching advertisement-generation jobs.

    Implementations receive the primary key of an already persisted job and
    notify a background worker that the job is ready to process. Persisting the
    job before dispatch ensures a transport failure cannot lose generation
    work.

    """

    async def dispatch(self, job_id: int) -> None:
        """
        Dispatch a persisted advertisement-generation job.

        Args:
            job_id: Primary key of the advertisement-generation job to dispatch.

        """
        ...


class AdvertisementGenerationService:
    """
    Coordinate durable generation of final real-estate advertisements.

    The service builds an immutable snapshot from successful normalization jobs
    that describe real-estate photos, creates at most one generation job for
    each unique snapshot, and optionally dispatches new jobs to a background
    worker. Claimed jobs are converted into validated advertisement input and
    sent to the configured generation client.

    Successful advertisement text, raw provider responses, retry state,
    terminal errors, and lifecycle timestamps are persisted through the job
    repository. Transient provider failures are retried with capped exponential
    backoff, while all other processing failures mark the claimed job as
    failed.

    Attributes:
        _jobs_repo: Repository used to load normalization snapshots and create,
            claim, retrieve, and update advertisement-generation jobs.
        _settings: Application settings containing model, prompt, and retry
            configuration.
        _client: Client used to generate advertisement text from eligible
            normalized photo attributes.
        _dispatcher: Optional transport used to notify a background worker
            after a job is persisted.

    """

    def __init__(
        self,
        jobs_repo,
        settings: Settings,
        client: AdvertisementClient | None = None,
        dispatcher: AdvertisementGenerationDispatcher | None = None,
    ) -> None:
        """
        Initialize the advertisement-generation service.

        Args:
            jobs_repo: Repository used to coordinate normalization snapshots and
                advertisement-generation jobs.
            settings: Application settings containing OpenRouter advertisement
                generation and retry configuration.
            client: Optional advertisement-generation client. When omitted, an
                ``OpenRouterAdvertisementClient`` is created from ``settings``.
            dispatcher: Optional background-job dispatcher. Dispatch errors are
                logged while the durable generation job remains queued for
                reconciliation.

        """
        self._jobs_repo = jobs_repo
        self._settings = settings
        self._client = client or OpenRouterAdvertisementClient(settings)
        self._dispatcher = dispatcher

    async def create_job(self, real_estate_id: int) -> AdvertisementGenerationJob | None:
        """
        Create and optionally dispatch a job for the latest ready snapshot.

        The ready normalization snapshot is filtered to photos whose validated
        attributes classify them as real estate. The ordered eligible
        normalization-job IDs are hashed to make creation idempotent: an
        existing job for the same real estate and snapshot is returned instead
        of creating duplicate work. New jobs preserve the configured provider,
        model, prompt, and attempt limit for auditability.

        Dispatch occurs only after the new job is persisted. Dispatcher
        failures are logged and suppressed so reconciliation can dispatch the
        queued job later.

        Args:
            real_estate_id: Primary key of the real estate whose normalized
                photos should be used to generate an advertisement.

        Returns:
            The existing or newly persisted advertisement-generation job.
            Returns ``None`` when no ready normalization snapshot exists or
            when the snapshot contains no photos classified as real estate.

        Raises:
            ValidationError: If a normalization job contains invalid persisted
                image attributes.
            SQLAlchemyError: If loading or persisting generation data fails.

        """
        snapshot = await self._jobs_repo.get_ready_snapshot(real_estate_id)
        if snapshot is None:
            return None
        eligible = [job for job in snapshot if NormalizedImageAttributes.model_validate(job.attributes).is_real_estate]
        excluded = [job.id for job in snapshot if job not in eligible]
        if not eligible:
            logger.info(
                "advertisement_generation_skipped",
                real_estate_id=real_estate_id,
                reason="no_real_estate_photos",
                excluded_normalization_job_ids=excluded,
            )
            return None
        job_ids = [job.id for job in eligible]
        snapshot_hash = hashlib.sha256(",".join(map(str, job_ids)).encode()).hexdigest()
        existing = await self._jobs_repo.get_for_snapshot(real_estate_id, snapshot_hash)
        if existing is not None:
            return existing
        now = datetime.now(UTC)
        job = await self._jobs_repo.add(
            AdvertisementGenerationJob(
                real_estate_id=real_estate_id,
                state=AdvertisementGenerationState.QUEUED.value,
                normalization_job_ids=job_ids,
                snapshot_hash=snapshot_hash,
                run_number=1,
                provider="openrouter",
                model=self._settings.openrouter_llm_model,
                prompt=self._settings.llm_advertisement_prompt,
                attempt_count=0,
                max_attempts=self._settings.advertisement_generation_max_attempts,
                next_attempt_at=now,
                created_at=now,
                updated_at=now,
            )
        )
        if self._dispatcher:
            await self._dispatch(job)
        return job

    async def create_manual_job(self, real_estate_id: int) -> AdvertisementGenerationJob | None:
        """
        Create and dispatch a manual generation run for the latest snapshot.

        The real estate and its current uploads are locked while the latest
        complete normalization snapshot is validated. Normalization jobs that
        do not represent real-estate photos are excluded before the immutable
        snapshot hash is calculated. Unlike automatic generation, each manual
        request creates a new sequential run for the same eligible snapshot.

        The persisted job remains queued if no dispatcher is configured or
        dispatching fails. Dispatch failures are logged by ``_dispatch`` and
        are not propagated to the caller.

        Args:
            real_estate_id: Primary key of the real estate for which to create
                a new advertisement-generation run.

        Returns:
            The newly persisted and optionally dispatched generation job, or
            ``None`` when the real estate does not exist.

        Raises:
            AdvertisementGenerationUnavailableError: If the latest photo
                snapshot is incomplete, contains unsuccessful processing work,
                or has no eligible real-estate photos.

        """
        if not await self._jobs_repo.lock_real_estate(real_estate_id):
            return None
        snapshot = await self._jobs_repo.get_ready_snapshot(real_estate_id, lock_uploads=True)
        if snapshot is None:
            error_message = "Latest photo snapshot is not ready"
            raise AdvertisementGenerationUnavailableError(error_message)
        eligible = [job for job in snapshot if NormalizedImageAttributes.model_validate(job.attributes).is_real_estate]
        if not eligible:
            error_message = "Latest photo snapshot has no real-estate photos"
            raise AdvertisementGenerationUnavailableError(error_message)
        now = datetime.now(UTC)
        job_ids = [job.id for job in eligible]
        job = await self._jobs_repo.add_next_run(
            AdvertisementGenerationJob(
                real_estate_id=real_estate_id,
                state=AdvertisementGenerationState.QUEUED.value,
                normalization_job_ids=job_ids,
                snapshot_hash=hashlib.sha256(",".join(map(str, job_ids)).encode()).hexdigest(),
                run_number=1,
                provider="openrouter",
                model=self._settings.openrouter_llm_model,
                prompt=self._settings.llm_advertisement_prompt,
                attempt_count=0,
                max_attempts=self._settings.advertisement_generation_max_attempts,
                next_attempt_at=now,
                created_at=now,
                updated_at=now,
            )
        )
        if self._dispatcher:
            await self._dispatch(job)
        return job

    async def _dispatch(self, job: AdvertisementGenerationJob) -> None:
        dispatcher = self._dispatcher
        if dispatcher is None:
            return
        try:
            await dispatcher.dispatch(job.id)
        except Exception as exc:
            logger.exception("advertisement_generation_dispatch_failed", job_id=job.id, error_type=type(exc).__name__)

    async def get_job(self, job_id: int) -> AdvertisementGenerationJob | None:
        """
        Return an advertisement-generation job by primary key.

        Args:
            job_id: Primary key of the advertisement-generation job.

        Returns:
            The matching advertisement-generation job, or ``None`` when it
            does not exist.

        Raises:
            SQLAlchemyError: If loading the job fails.

        """
        return await self._jobs_repo.get(job_id)

    async def process_job(self, job_id: int) -> AdvertisementGenerationJob | None:
        """
        Claim and execute one due advertisement-generation job.

        The repository atomically claims an eligible queued job before the
        generation client is called. Normalized attributes from the persisted
        snapshot are converted into ordered photo inputs and combined with the
        real-estate name. A successful client response stores both the final
        advertisement text and the raw provider response.

        A transient provider failure returns the job to the queue with capped
        exponential backoff while attempts remain. A transient failure on the
        final attempt, invalid persisted attributes, invalid provider output,
        and all other processing failures mark the job as terminally failed.

        Args:
            job_id: Primary key of the advertisement-generation job to process.

        Returns:
            The persisted job after success, retry scheduling, or terminal
            failure. Returns ``None`` when the job is missing, not due, already
            claimed, or has exhausted its attempts.

        Raises:
            SQLAlchemyError: If the job cannot be claimed or a state transition
                cannot be persisted.

        """
        job = await self._jobs_repo.claim_due(job_id, datetime.now(UTC))
        if job is None:
            return None
        try:
            normalizations = await self._jobs_repo.get_normalizations(job.normalization_job_ids)
            photos = []
            for normalization in normalizations:
                attributes = NormalizedImageAttributes.model_validate(normalization.attributes)
                photos.append(
                    AdvertisementPhotoAttributes(
                        normalization_job_id=normalization.id,
                        room_type=attributes.room_type,
                        visible_features=attributes.visible_features,
                        quality=attributes.quality,
                        style=attributes.style,
                    )
                )
            description, raw_response = await self._client.generate(
                AdvertisementGenerationInput(real_estate_name=job.real_estate.name, photos=photos)
            )
        except TransientVLMError as exc:
            if job.attempt_count < job.max_attempts:
                now = datetime.now(UTC)
                delay = min(
                    self._settings.advertisement_generation_retry_initial_delay_seconds
                    * (3 ** (job.attempt_count - 1)),
                    self._settings.advertisement_generation_retry_max_delay_seconds,
                )
                job.state = AdvertisementGenerationState.QUEUED.value
                job.error_message = str(exc)
                job.next_attempt_at = now + timedelta(seconds=delay)
                job.updated_at = now
                return await self._jobs_repo.save(job)
            return await self._mark_failed(job, str(exc))
        except Exception as exc:
            return await self._mark_failed(job, str(exc))
        now = datetime.now(UTC)
        job.state = AdvertisementGenerationState.SUCCEEDED.value
        job.description = description
        job.raw_response = raw_response
        job.error_message = None
        job.completed_at = now
        job.updated_at = now
        return await self._jobs_repo.save(job)

    async def _mark_failed(self, job: AdvertisementGenerationJob, error: str) -> AdvertisementGenerationJob:
        """
        Persist a terminal advertisement-generation failure.

        Args:
            job: Claimed advertisement-generation job to mark as failed.
            error: Human-readable provider, validation, or processing error to
                persist.

        Returns:
            The persisted failed advertisement-generation job.

        Raises:
            SQLAlchemyError: If the failed state cannot be persisted.

        """
        now = datetime.now(UTC)
        job.state = AdvertisementGenerationState.FAILED.value
        job.error_message = error
        job.completed_at = now
        job.updated_at = now
        return await self._jobs_repo.save(job)
