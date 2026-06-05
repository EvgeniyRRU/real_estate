"""Image processing job repository abstractions and SQLAlchemy implementation."""

from abc import ABC, abstractmethod

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.image_processing import ImageProcessingJob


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
