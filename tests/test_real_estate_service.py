from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from app.models.image_processing import ImageProcessingJob, ImageProcessingState
from app.models.real_estate import RealEstate
from app.models.upload import Upload
from app.services.real_estates import RealEstateService, RealEstateStatus
from fastapi import UploadFile
from starlette.datastructures import Headers

if TYPE_CHECKING:
    from app.repositories.real_estates import AbstractRealEstateRepository
    from app.services.image_processing import ImageProcessingService
    from app.services.uploads import UploadService


NOW = datetime(2026, 6, 8, tzinfo=UTC)


def make_upload(
    upload_id: int,
    jobs: list[ImageProcessingJob] | None = None,
    created_at: datetime = NOW,
) -> Upload:
    upload = Upload(
        id=upload_id,
        original_filename=f"photo-{upload_id}.jpg",
        stored_filename=f"stored-{upload_id}.jpg",
        file_path=f"/tmp/stored-{upload_id}.jpg",
        content_type="image/jpeg",
        size_bytes=10,
        created_at=created_at,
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


def make_service(
    real_estates_repo: object,
    upload_service: object | None = None,
    processing_service: object | None = None,
) -> RealEstateService:
    return RealEstateService(
        real_estates_repo=cast("AbstractRealEstateRepository", real_estates_repo),
        upload_service=cast("UploadService", upload_service),
        processing_service=cast("ImageProcessingService", processing_service),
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


def test_real_estate_service_uses_newest_processing_job_for_status_and_detail() -> None:
    upload = make_upload(
        1,
        [
            make_job(1, 1, ImageProcessingState.FAILED, NOW - timedelta(minutes=1)),
            make_job(2, 1, ImageProcessingState.SUCCEEDED, NOW),
        ],
    )
    real_estate = RealEstate(id=7, name="Apartment", created_at=NOW, updated_at=NOW)
    real_estate.photos = [upload]

    detail = RealEstateService.build_detail(real_estate)

    assert detail.status == RealEstateStatus.COMPLETED
    assert detail.photos[0].latest_processing_job is not None
    assert detail.photos[0].latest_processing_job.id == 2


@pytest.mark.asyncio
async def test_real_estate_service_lists_newest_successful_result_per_photo_in_upload_order() -> None:
    older_success = make_job(1, 1, ImageProcessingState.SUCCEEDED, NOW - timedelta(minutes=3))
    older_success.description = "Older kitchen."
    newer_success = make_job(2, 1, ImageProcessingState.SUCCEEDED, NOW - timedelta(minutes=2))
    newer_success.description = "Updated kitchen.\n|is_real_estate: true|\n|room_type: kitchen|"
    newest_failed = make_job(3, 1, ImageProcessingState.FAILED, NOW - timedelta(minutes=1))
    second_success = make_job(4, 2, ImageProcessingState.SUCCEEDED, NOW)
    second_success.description = "Bright bedroom."
    real_estate = RealEstate(id=7, name="Apartment", created_at=NOW, updated_at=NOW)
    real_estate.photos = [
        make_upload(2, [second_success], created_at=NOW),
        make_upload(1, [older_success, newer_success, newest_failed], created_at=NOW - timedelta(hours=1)),
        make_upload(3, [make_job(5, 3, ImageProcessingState.QUEUED, NOW)], created_at=NOW + timedelta(hours=1)),
    ]

    class FakeRealEstateRepository:
        async def get(self, real_estate_id: int) -> RealEstate | None:
            return real_estate if real_estate_id == real_estate.id else None

    service = make_service(FakeRealEstateRepository())

    results = await service.list_processing_results(real_estate.id)

    assert results is not None
    assert [result.model_dump() for result in results] == [
        {
            "upload_id": 1,
            "processing_job_id": 2,
            "description": "Updated kitchen.\n|is_real_estate: true|\n|room_type: kitchen|",
            "attributes": {
                "is_real_estate": True,
                "room_type": "kitchen",
                "furniture": None,
                "quality": None,
                "details": None,
            },
        },
        {
            "upload_id": 2,
            "processing_job_id": 4,
            "description": "Bright bedroom.",
            "attributes": {
                "is_real_estate": None,
                "room_type": None,
                "furniture": None,
                "quality": None,
                "details": None,
            },
        },
    ]


@pytest.mark.asyncio
async def test_real_estate_service_processing_results_distinguishes_missing_from_empty() -> None:
    real_estate = RealEstate(id=7, name="Apartment", created_at=NOW, updated_at=NOW)
    real_estate.photos = []

    class FakeRealEstateRepository:
        async def get(self, real_estate_id: int) -> RealEstate | None:
            return real_estate if real_estate_id == real_estate.id else None

    service = make_service(FakeRealEstateRepository())

    assert await service.list_processing_results(real_estate.id) == []
    assert await service.list_processing_results(404) is None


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

    service = make_service(FakeRealEstateRepository(), FakeUploadService(), FakeProcessingService())
    file = UploadFile(
        file=BytesIO(b"image"),
        filename="photo.jpg",
        headers=Headers({"content-type": "image/jpeg"}),
    )

    photo = await service.add_photo(real_estate.id, file)

    assert photo is not None
    assert photo.upload.id == upload.id
    assert photo.latest_processing_job is not None
    assert photo.latest_processing_job.id == job.id
