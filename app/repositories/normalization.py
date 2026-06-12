from abc import ABC, abstractmethod
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.image_processing import ImageProcessingJob, ImageProcessingState
from app.models.normalization import NormalizationJob, NormalizationState
from app.models.upload import Upload


class AbstractNormalizationJobRepository(ABC):
    async def add(self, job: NormalizationJob) -> NormalizationJob:
        return await self._add(job)

    async def get(self, job_id: int) -> NormalizationJob | None:
        return await self._get(job_id)

    async def get_for_image_processing_job(self, image_job_id: int) -> NormalizationJob | None:
        return await self._get_for_image_processing_job(image_job_id)

    async def save(self, job: NormalizationJob) -> NormalizationJob:
        return await self._save(job)

    @abstractmethod
    async def _add(self, job: NormalizationJob) -> NormalizationJob: ...

    @abstractmethod
    async def _get(self, job_id: int) -> NormalizationJob | None: ...

    @abstractmethod
    async def _get_for_image_processing_job(self, image_job_id: int) -> NormalizationJob | None: ...

    @abstractmethod
    async def _save(self, job: NormalizationJob) -> NormalizationJob: ...

    async def claim_due(self, job_id: int, now: datetime) -> NormalizationJob | None:
        raise NotImplementedError

    async def list_due(self, now: datetime) -> list[NormalizationJob]:
        raise NotImplementedError

    async def reset_stale(self, cutoff: datetime, now: datetime) -> list[int]:
        raise NotImplementedError

    async def list_successful_image_jobs_without_normalization(self) -> list[int]:
        raise NotImplementedError

    async def get_real_estate_id(self, job: NormalizationJob) -> int | None:
        raise NotImplementedError


class SqlAlchemyNormalizationJobRepository(AbstractNormalizationJobRepository):
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def _add(self, job: NormalizationJob) -> NormalizationJob:
        self._db.add(job)
        try:
            await self._db.commit()
        except IntegrityError:
            await self._db.rollback()
            existing = await self._get_for_image_processing_job(job.image_processing_job_id)
            if existing is None:
                raise
            return existing
        await self._db.refresh(job)
        return job

    async def _get(self, job_id: int) -> NormalizationJob | None:
        return await self._db.get(NormalizationJob, job_id)

    async def _get_for_image_processing_job(self, image_job_id: int) -> NormalizationJob | None:
        return await self._db.scalar(
            select(NormalizationJob).where(NormalizationJob.image_processing_job_id == image_job_id)
        )

    async def _save(self, job: NormalizationJob) -> NormalizationJob:
        await self._db.commit()
        await self._db.refresh(job)
        return job

    async def claim_due(self, job_id: int, now: datetime) -> NormalizationJob | None:
        claimed_id = await self._db.scalar(
            update(NormalizationJob)
            .where(
                NormalizationJob.id == job_id,
                NormalizationJob.state == NormalizationState.QUEUED.value,
                NormalizationJob.next_attempt_at <= now,
                NormalizationJob.attempt_count < NormalizationJob.max_attempts,
            )
            .values(
                state=NormalizationState.PROCESSING.value,
                attempt_count=NormalizationJob.attempt_count + 1,
                started_at=func.coalesce(NormalizationJob.started_at, now),
                updated_at=now,
            )
            .returning(NormalizationJob.id)
        )
        await self._db.commit()
        if claimed_id is None:
            return None
        return await self._db.get(
            NormalizationJob,
            claimed_id,
            options=(selectinload(NormalizationJob.image_processing_job),),
        )

    async def list_due(self, now: datetime) -> list[NormalizationJob]:
        return list(
            await self._db.scalars(
                select(NormalizationJob)
                .where(
                    NormalizationJob.state == NormalizationState.QUEUED.value,
                    NormalizationJob.next_attempt_at <= now,
                    NormalizationJob.attempt_count < NormalizationJob.max_attempts,
                )
                .order_by(NormalizationJob.next_attempt_at, NormalizationJob.id)
            )
        )

    async def reset_stale(self, cutoff: datetime, now: datetime) -> list[int]:
        stale_ids = list(
            await self._db.scalars(
                update(NormalizationJob)
                .where(
                    NormalizationJob.state == NormalizationState.PROCESSING.value,
                    NormalizationJob.updated_at < cutoff,
                    NormalizationJob.attempt_count < NormalizationJob.max_attempts,
                )
                .values(
                    state=NormalizationState.QUEUED.value,
                    next_attempt_at=now,
                    updated_at=now,
                    error_message="Normalization worker stopped before completion",
                )
                .returning(NormalizationJob.id)
            )
        )
        await self._db.execute(
            update(NormalizationJob)
            .where(
                NormalizationJob.state == NormalizationState.PROCESSING.value,
                NormalizationJob.updated_at < cutoff,
                NormalizationJob.attempt_count >= NormalizationJob.max_attempts,
            )
            .values(
                state=NormalizationState.FAILED.value,
                completed_at=now,
                updated_at=now,
                error_message="Normalization worker stopped during the final attempt",
            )
        )
        await self._db.commit()
        return stale_ids

    async def list_successful_image_jobs_without_normalization(self) -> list[int]:
        return list(
            await self._db.scalars(
                select(ImageProcessingJob.id)
                .outerjoin(NormalizationJob)
                .where(
                    ImageProcessingJob.state == ImageProcessingState.SUCCEEDED.value,
                    ImageProcessingJob.description.is_not(None),
                    NormalizationJob.id.is_(None),
                )
                .order_by(ImageProcessingJob.id)
            )
        )

    async def get_real_estate_id(self, job: NormalizationJob) -> int | None:
        return await self._db.scalar(
            select(Upload.real_estate_id)
            .join(ImageProcessingJob, ImageProcessingJob.upload_id == Upload.id)
            .where(ImageProcessingJob.id == job.image_processing_job_id)
        )
