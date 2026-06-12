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


class AdvertisementGenerationDispatcher(Protocol):
    async def dispatch(self, job_id: int) -> None: ...


class AdvertisementGenerationService:
    def __init__(
        self,
        jobs_repo,
        settings: Settings,
        client: AdvertisementClient | None = None,
        dispatcher: AdvertisementGenerationDispatcher | None = None,
    ) -> None:
        self._jobs_repo = jobs_repo
        self._settings = settings
        self._client = client or OpenRouterAdvertisementClient(settings)
        self._dispatcher = dispatcher

    async def create_job(self, real_estate_id: int) -> AdvertisementGenerationJob | None:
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
            try:
                await self._dispatcher.dispatch(job.id)
            except Exception as exc:
                logger.exception("advertisement_generation_dispatch_failed", job_id=job.id, error_type=type(exc).__name__)
        return job

    async def get_job(self, job_id: int) -> AdvertisementGenerationJob | None:
        return await self._jobs_repo.get(job_id)

    async def process_job(self, job_id: int) -> AdvertisementGenerationJob | None:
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
                    self._settings.advertisement_generation_retry_initial_delay_seconds * (3 ** (job.attempt_count - 1)),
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
        now = datetime.now(UTC)
        job.state = AdvertisementGenerationState.FAILED.value
        job.error_message = error
        job.completed_at = now
        job.updated_at = now
        return await self._jobs_repo.save(job)
