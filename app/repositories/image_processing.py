"""Image processing job repository abstractions and SQLAlchemy implementation."""

from abc import ABC, abstractmethod
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.image_processing import ImageProcessingJob, ImageProcessingState


class AbstractImageProcessingJobRepository(ABC):
    """Persistence boundary for image processing jobs."""

    async def add(self, job: ImageProcessingJob) -> ImageProcessingJob:
        """Persist and return an image processing job."""
        return await self._add(job)

    async def get(self, job_id: int) -> ImageProcessingJob | None:
        """Return an image processing job by id when it exists."""
        return await self._get(job_id)

    async def get_with_upload(self, job_id: int) -> ImageProcessingJob | None:
        """Return an image processing job with its upload relationship loaded."""
        return await self._get_with_upload(job_id)

    async def list_for_upload(self, upload_id: int) -> list[ImageProcessingJob]:
        """Return processing jobs for an upload newest first."""
        return await self._list_for_upload(upload_id)

    async def save(self, job: ImageProcessingJob) -> ImageProcessingJob:
        """Persist changes to an existing image processing job."""
        return await self._save(job)

    async def claim_due(self, job_id: int, now: datetime) -> ImageProcessingJob | None:
        """Atomically claim a due queued job when supported by the repository."""
        job = await self.get_with_upload(job_id)
        if (
            job is None
            or job.state != ImageProcessingState.QUEUED.value
            or (job.next_attempt_at is not None and job.next_attempt_at > now)
            or (job.attempt_count or 0) >= (job.max_attempts or 3)
        ):
            return None
        job.state = ImageProcessingState.PROCESSING.value
        job.attempt_count = (job.attempt_count or 0) + 1
        job.started_at = job.started_at or now
        job.updated_at = now
        return await self.save(job)

    async def list_due(self, now: datetime) -> list[ImageProcessingJob]:
        """Return queued jobs whose next attempt is due."""
        raise NotImplementedError

    async def reset_stale(self, cutoff: datetime, now: datetime) -> list[int]:
        """Reset stale processing jobs and return their ids."""
        raise NotImplementedError

    @abstractmethod
    async def _add(self, job: ImageProcessingJob) -> ImageProcessingJob:
        pass

    @abstractmethod
    async def _get(self, job_id: int) -> ImageProcessingJob | None:
        pass

    @abstractmethod
    async def _get_with_upload(self, job_id: int) -> ImageProcessingJob | None:
        pass

    @abstractmethod
    async def _list_for_upload(self, upload_id: int) -> list[ImageProcessingJob]:
        pass

    @abstractmethod
    async def _save(self, job: ImageProcessingJob) -> ImageProcessingJob:
        pass


class SqlAlchemyImageProcessingJobRepository(AbstractImageProcessingJobRepository):
    """SQLAlchemy-backed image processing job repository."""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def _add(self, job: ImageProcessingJob) -> ImageProcessingJob:
        self._db.add(job)
        await self._db.commit()
        await self._db.refresh(job)
        return job

    async def _get(self, job_id: int) -> ImageProcessingJob | None:
        return await self._db.get(ImageProcessingJob, job_id)

    async def _get_with_upload(self, job_id: int) -> ImageProcessingJob | None:
        return await self._db.get(
            ImageProcessingJob,
            job_id,
            options=(selectinload(ImageProcessingJob.upload),),
        )

    async def _list_for_upload(self, upload_id: int) -> list[ImageProcessingJob]:
        jobs = await self._db.scalars(
            select(ImageProcessingJob)
            .where(ImageProcessingJob.upload_id == upload_id)
            .order_by(ImageProcessingJob.created_at.desc(), ImageProcessingJob.id.desc())
        )
        return list(jobs)

    async def _save(self, job: ImageProcessingJob) -> ImageProcessingJob:
        await self._db.commit()
        await self._db.refresh(job)
        return job

    async def claim_due(self, job_id: int, now: datetime) -> ImageProcessingJob | None:
        claimed_id = await self._db.scalar(
            update(ImageProcessingJob)
            .where(
                ImageProcessingJob.id == job_id,
                ImageProcessingJob.state == ImageProcessingState.QUEUED.value,
                ImageProcessingJob.next_attempt_at <= now,
                ImageProcessingJob.attempt_count < ImageProcessingJob.max_attempts,
            )
            .values(
                state=ImageProcessingState.PROCESSING.value,
                attempt_count=ImageProcessingJob.attempt_count + 1,
                started_at=func.coalesce(ImageProcessingJob.started_at, now),
                updated_at=now,
            )
            .returning(ImageProcessingJob.id)
        )
        await self._db.commit()
        if claimed_id is None:
            return None
        return await self.get_with_upload(claimed_id)

    async def list_due(self, now: datetime) -> list[ImageProcessingJob]:
        jobs = await self._db.scalars(
            select(ImageProcessingJob)
            .where(
                ImageProcessingJob.state == ImageProcessingState.QUEUED.value,
                ImageProcessingJob.next_attempt_at <= now,
                ImageProcessingJob.attempt_count < ImageProcessingJob.max_attempts,
            )
            .order_by(ImageProcessingJob.next_attempt_at, ImageProcessingJob.id)
        )
        return list(jobs)

    async def reset_stale(self, cutoff: datetime, now: datetime) -> list[int]:
        await self._db.execute(
            update(ImageProcessingJob)
            .where(
                ImageProcessingJob.state == ImageProcessingState.PROCESSING.value,
                ImageProcessingJob.updated_at < cutoff,
                ImageProcessingJob.attempt_count >= ImageProcessingJob.max_attempts,
            )
            .values(
                state=ImageProcessingState.FAILED.value,
                completed_at=now,
                updated_at=now,
                error_message="Processing worker stopped during the final attempt",
            )
        )
        stale_ids = list(
            await self._db.scalars(
                update(ImageProcessingJob)
                .where(
                    ImageProcessingJob.state == ImageProcessingState.PROCESSING.value,
                    ImageProcessingJob.updated_at < cutoff,
                    ImageProcessingJob.attempt_count < ImageProcessingJob.max_attempts,
                )
                .values(
                    state=ImageProcessingState.QUEUED.value,
                    next_attempt_at=now,
                    updated_at=now,
                    error_message="Processing worker stopped before completion",
                )
                .returning(ImageProcessingJob.id)
            )
        )
        await self._db.commit()
        return stale_ids
