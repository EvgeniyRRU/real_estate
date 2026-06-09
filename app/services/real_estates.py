"""Real-estate photo grouping and aggregate processing status."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.models.image_processing import ImageProcessingJob, ImageProcessingState
from app.models.real_estate import RealEstate, RealEstateStatus
from app.schemas.image_processing import ImageProcessingJobRead
from app.schemas.real_estate import (
    RealEstateDetailRead,
    RealEstatePhotoRead,
    RealEstateProcessingResultRead,
    RealEstateSummaryRead,
)
from app.schemas.upload import UploadRead
from app.services.real_estate_description_parser import parse_real_estate_description

if TYPE_CHECKING:
    from fastapi import UploadFile

    from app.repositories.real_estates import AbstractRealEstateRepository
    from app.services.image_processing import ImageProcessingService
    from app.services.uploads import UploadService


class UnsupportedRealEstatePhotoError(ValueError):
    """Raised when a real-estate photo is not an image."""


class RealEstateService:
    """Coordinate real-estate objects, their photos, and image processing."""

    def __init__(
        self,
        real_estates_repo: AbstractRealEstateRepository,
        upload_service: UploadService,
        processing_service: ImageProcessingService,
    ) -> None:
        self._real_estates_repo = real_estates_repo
        self._upload_service = upload_service
        self._processing_service = processing_service

    async def create(self, name: str) -> RealEstateSummaryRead:
        real_estate = RealEstate(name=name, photos=[])
        real_estate = await self._real_estates_repo.add(real_estate)
        return self.build_summary(real_estate)

    async def list(self) -> list[RealEstateSummaryRead]:
        return [self.build_summary(real_estate) for real_estate in await self._real_estates_repo.list()]

    async def get(self, real_estate_id: int) -> RealEstateDetailRead | None:
        real_estate = await self._real_estates_repo.get(real_estate_id)
        if real_estate is None:
            return None
        return self.build_detail(real_estate)

    async def list_processing_results(self, real_estate_id: int) -> list[RealEstateProcessingResultRead] | None:
        real_estate = await self._real_estates_repo.get(real_estate_id)
        if real_estate is None:
            return None

        results = []
        for upload in sorted(real_estate.photos, key=lambda item: (item.created_at, item.id)):
            latest_successful_job = self._latest_successful_job(upload.processing_jobs)
            if latest_successful_job is None or latest_successful_job.description is None:
                continue
            results.append(
                RealEstateProcessingResultRead(
                    upload_id=upload.id,
                    processing_job_id=latest_successful_job.id,
                    description=latest_successful_job.description,
                    attributes=parse_real_estate_description(latest_successful_job.description),
                )
            )
        return results

    async def add_photo(self, real_estate_id: int, file: UploadFile) -> RealEstatePhotoRead | None:
        real_estate = await self._real_estates_repo.get(real_estate_id)
        if real_estate is None:
            return None
        if not file.content_type or not file.content_type.startswith("image/"):
            raise UnsupportedRealEstatePhotoError

        upload = await self._upload_service.save(file, real_estate_id=real_estate.id)
        job = await self._processing_service.create_job(upload.id)
        return RealEstatePhotoRead(
            upload=UploadRead.model_validate(upload),
            latest_processing_job=ImageProcessingJobRead.model_validate(job) if job is not None else None,
        )

    @staticmethod
    def build_summary(real_estate: RealEstate) -> RealEstateSummaryRead:
        processing_count = 0
        succeeded_count = 0
        failed_count = 0

        for photo in real_estate.photos:
            latest_job = RealEstateService._latest_job(photo.processing_jobs)
            if latest_job is None or latest_job.state in {
                ImageProcessingState.QUEUED.value,
                ImageProcessingState.PROCESSING.value,
            }:
                processing_count += 1
            elif latest_job.state == ImageProcessingState.SUCCEEDED.value:
                succeeded_count += 1
            elif latest_job.state == ImageProcessingState.FAILED.value:
                failed_count += 1

        if not real_estate.photos:
            status = RealEstateStatus.EMPTY
        elif processing_count:
            status = RealEstateStatus.PROCESSING
        elif failed_count:
            status = RealEstateStatus.COMPLETED_WITH_ERRORS
        else:
            status = RealEstateStatus.COMPLETED

        return RealEstateSummaryRead(
            id=real_estate.id,
            name=real_estate.name,
            status=status,
            photo_count=len(real_estate.photos),
            processing_count=processing_count,
            succeeded_count=succeeded_count,
            failed_count=failed_count,
            created_at=real_estate.created_at,
            updated_at=real_estate.updated_at,
        )

    @staticmethod
    def build_detail(real_estate: RealEstate) -> RealEstateDetailRead:
        summary = RealEstateService.build_summary(real_estate)
        photos = []
        for upload in sorted(real_estate.photos, key=lambda item: (item.created_at, item.id)):
            latest_job = RealEstateService._latest_job(upload.processing_jobs)
            photos.append(
                RealEstatePhotoRead(
                    upload=UploadRead.model_validate(upload),
                    latest_processing_job=(
                        ImageProcessingJobRead.model_validate(latest_job) if latest_job is not None else None
                    ),
                )
            )
        return RealEstateDetailRead(**summary.model_dump(), photos=photos)

    @staticmethod
    def _latest_job(jobs: list[ImageProcessingJob]) -> ImageProcessingJob | None:
        if not jobs:
            return None
        minimum = datetime.min.replace(tzinfo=UTC)
        return max(jobs, key=lambda job: (job.created_at or minimum, job.id or 0))

    @staticmethod
    def _latest_successful_job(jobs: list[ImageProcessingJob]) -> ImageProcessingJob | None:
        successful_jobs = [job for job in jobs if job.state == ImageProcessingState.SUCCEEDED.value]
        return RealEstateService._latest_job(successful_jobs)
