"""Real-estate photo grouping and aggregate processing status."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.models.advertisement_generation import AdvertisementGenerationState
from app.models.image_processing import ImageProcessingJob, ImageProcessingState
from app.models.real_estate import RealEstate, RealEstateStatus
from app.schemas.normalization import NormalizedImageAttributes, RealEstatePhotoProcessingResult
from app.schemas.real_estate import RealEstateDetailRead, RealEstatePhotoRead, RealEstateSummaryRead
from app.schemas.upload import UploadRead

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

    async def get_processing_results(self, real_estate_id: int) -> list[RealEstatePhotoProcessingResult] | None:
        real_estate = await self._real_estates_repo.get(real_estate_id)
        if real_estate is None:
            return None
        results = []
        for upload in sorted(real_estate.photos, key=lambda item: (item.created_at, item.id)):
            image_job = self._latest_job(upload.processing_jobs)
            normalization_job = image_job.normalization_job if image_job is not None else None
            results.append(
                RealEstatePhotoProcessingResult(
                    upload_id=upload.id,
                    original_filename=upload.original_filename,
                    image_processing_job_id=image_job.id if image_job else None,
                    image_processing_state=image_job.state if image_job else None,
                    description=image_job.description if image_job else None,
                    normalization_job_id=normalization_job.id if normalization_job else None,
                    normalization_state=normalization_job.state if normalization_job else None,
                    normalization_error=normalization_job.error_message if normalization_job else None,
                    attributes=(
                        NormalizedImageAttributes.model_validate(normalization_job.attributes)
                        if normalization_job and normalization_job.attributes is not None
                        else None
                    ),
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
            processing_scheduled=job is not None,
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
        advertisement_jobs = getattr(real_estate, "advertisement_generation_jobs", [])
        latest_advertisement = max(
            advertisement_jobs,
            key=lambda job: (job.created_at or datetime.min.replace(tzinfo=UTC), job.id or 0),
            default=None,
        )
        latest_successful_advertisement = max(
            (
                job
                for job in advertisement_jobs
                if job.state == AdvertisementGenerationState.SUCCEEDED.value and job.description
            ),
            key=lambda job: (job.created_at or datetime.min.replace(tzinfo=UTC), job.id or 0),
            default=None,
        )
        photos = [
            RealEstatePhotoRead(
                upload=UploadRead.model_validate(upload),
                processing_scheduled=bool(upload.processing_jobs),
            )
            for upload in sorted(real_estate.photos, key=lambda item: (item.created_at, item.id))
        ]
        return RealEstateDetailRead(
            **summary.model_dump(),
            advertisement_generation_job_id=latest_advertisement.id if latest_advertisement else None,
            advertisement_generation_state=latest_advertisement.state if latest_advertisement else None,
            advertisement_description=(
                latest_successful_advertisement.description if latest_successful_advertisement else None
            ),
            advertisement_generation_error=latest_advertisement.error_message if latest_advertisement else None,
            photos=photos,
        )

    @staticmethod
    def _latest_job(jobs: list[ImageProcessingJob]) -> ImageProcessingJob | None:
        if not jobs:
            return None
        minimum = datetime.min.replace(tzinfo=UTC)
        return max(jobs, key=lambda job: (job.created_at or minimum, job.id or 0))
