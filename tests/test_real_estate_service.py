from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path

import pytest
from fastapi import UploadFile
from starlette.datastructures import Headers

from app.models.image_processing import ImageProcessingJob, ImageProcessingState
from app.models.real_estate import RealEstate
from app.models.upload import Upload
from app.services.real_estates import RealEstateService, RealEstateStatus


NOW = datetime(2026, 6, 8, tzinfo=UTC)


def make_upload(upload_id: int, jobs: list[ImageProcessingJob] | None = None) -> Upload:
    upload = Upload(
        id=upload_id,
        original_filename=f"photo-{upload_id}.jpg",
        stored_filename=f"stored-{upload_id}.jpg",
        file_path=f"/tmp/stored-{upload_id}.jpg",
        content_type="image/jpeg",
        size_bytes=10,
        created_at=NOW,
    )
    upload.processing_jobs = jobs or []
    return upload


def make_job(job_id: int, upload_id: int, state: ImageProcessingState, created_at: datetime) -> ImageProcessingJob:
    return ImageProcessingJob(
        id=job_id,
        upload_id=upload_id,
        state=state.value,
        provider="openrouter",
        model="openai/gpt-4.1-mini",
        prompt="Describe the image.",
        description="A room." if state == ImageProcessingState.SUCCEEDED else None,
        error_message="provider error" if state == ImageProcessingState.FAILED else None,
        created_at=created_at,
        updated_at=created_at,
        attempt_count=1,
        max_attempts=3,
        next_attempt_at=created_at,
    )


@pytest.mark.parametrize(
    ("uploads", "expected_status", "processing", "succeeded", "failed"),
    [
        ([], RealEstateStatus.EMPTY, 0, 0, 0),
        ([make_upload(1)], RealEstateStatus.PROCESSING, 1, 0, 0),
        (
            [make_upload(1, [make_job(1, 1, ImageProcessingState.QUEUED, NOW)])],
            RealEstateStatus.PROCESSING,
            1,
            0,
            0,
        ),
        (
            [make_upload(1, [make_job(1, 1, ImageProcessingState.SUCCEEDED, NOW)])],
            RealEstateStatus.COMPLETED,
            0,
            1,
            0,
        ),
        (
            [
                make_upload(1, [make_job(1, 1, ImageProcessingState.SUCCEEDED, NOW)]),
                make_upload(2, [make_job(2, 2, ImageProcessingState.FAILED, NOW)]),
            ],
            RealEstateStatus.COMPLETED_WITH_ERRORS,
            0,
            1,
            1,
        ),
    ],
)
def test_real_estate_service_derives_aggregate_status(
    uploads: list[Upload],
    expected_status: RealEstateStatus,
    processing: int,
    succeeded: int,
    failed: int,
) -> None:
    real_estate = RealEstate(id=7, name="Apartment", created_at=NOW, updated_at=NOW)
    real_estate.photos = uploads

    summary = RealEstateService.build_summary(real_estate)

    assert summary.status == expected_status
    assert summary.photo_count == len(uploads)
    assert summary.processing_count == processing
    assert summary.succeeded_count == succeeded
    assert summary.failed_count == failed


@pytest.mark.parametrize(
    ("jobs", "expected_scheduled"),
    [
        ([], False),
        ([make_job(1, 1, ImageProcessingState.FAILED, NOW)], True),
        ([make_job(2, 1, ImageProcessingState.SUCCEEDED, NOW)], True),
    ],
)
def test_real_estate_service_reports_processing_scheduled_when_any_job_exists(
    jobs: list[ImageProcessingJob],
    expected_scheduled: bool,
) -> None:
    upload = make_upload(1, jobs)
    real_estate = RealEstate(id=7, name="Apartment", created_at=NOW, updated_at=NOW)
    real_estate.photos = [upload]

    detail = RealEstateService.build_detail(real_estate)

    assert detail.photos[0].processing_scheduled is expected_scheduled


@pytest.mark.asyncio
async def test_real_estate_service_uploads_photo_and_creates_processing_job(tmp_path: Path) -> None:
    real_estate = RealEstate(id=7, name="Apartment", created_at=NOW, updated_at=NOW)
    upload = make_upload(11)
    job = make_job(13, upload.id, ImageProcessingState.QUEUED, NOW)

    class FakeRealEstateRepository:
        async def get(self, real_estate_id: int) -> RealEstate | None:
            return real_estate if real_estate_id == real_estate.id else None

    class FakeUploadService:
        async def save(self, file: UploadFile, real_estate_id: int | None = None) -> Upload:
            assert real_estate_id == real_estate.id
            return upload

    class FakeProcessingService:
        async def create_job(self, upload_id: int) -> ImageProcessingJob | None:
            assert upload_id == upload.id
            return job

    service = RealEstateService(
        real_estates_repo=FakeRealEstateRepository(),
        upload_service=FakeUploadService(),
        processing_service=FakeProcessingService(),
    )
    file = UploadFile(
        file=BytesIO(b"image"),
        filename="photo.jpg",
        headers=Headers({"content-type": "image/jpeg"}),
    )

    photo = await service.add_photo(real_estate.id, file)

    assert photo is not None
    assert photo.upload.id == upload.id
    assert photo.processing_scheduled is True


@pytest.mark.asyncio
async def test_real_estate_service_reports_processing_not_scheduled_when_job_creation_returns_none() -> None:
    real_estate = RealEstate(id=7, name="Apartment", created_at=NOW, updated_at=NOW)
    upload = make_upload(11)

    class FakeRealEstateRepository:
        async def get(self, real_estate_id: int) -> RealEstate | None:
            return real_estate if real_estate_id == real_estate.id else None

    class FakeUploadService:
        async def save(self, file: UploadFile, real_estate_id: int | None = None) -> Upload:
            return upload

    class FakeProcessingService:
        async def create_job(self, upload_id: int) -> None:
            return None

    service = RealEstateService(
        real_estates_repo=FakeRealEstateRepository(),
        upload_service=FakeUploadService(),
        processing_service=FakeProcessingService(),
    )
    file = UploadFile(
        file=BytesIO(b"image"),
        filename="photo.jpg",
        headers=Headers({"content-type": "image/jpeg"}),
    )

    photo = await service.add_photo(real_estate.id, file)

    assert photo is not None
    assert photo.processing_scheduled is False
