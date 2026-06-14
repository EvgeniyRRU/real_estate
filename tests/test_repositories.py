import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from app.models.advertisement_generation import AdvertisementGenerationJob, AdvertisementGenerationState
from app.models.image_processing import ImageProcessingJob, ImageProcessingState
from app.models.normalization import NormalizationJob, NormalizationState
from app.models.real_estate import RealEstate
from app.models.upload import Upload
from app.repositories.advertisement_generation import SqlAlchemyAdvertisementGenerationJobRepository
from app.repositories.image_processing import SqlAlchemyImageProcessingJobRepository
from app.repositories.normalization import SqlAlchemyNormalizationJobRepository
from app.repositories.real_estates import SqlAlchemyRealEstateRepository
from app.repositories.uploads import SqlAlchemyUploadRepository
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


@pytest.mark.asyncio
async def test_real_estate_repository_add_refreshes_photos() -> None:
    db_session = AsyncMock(spec=AsyncSession)
    repository = SqlAlchemyRealEstateRepository(db_session)
    real_estate = RealEstate(name="Apartment", photos=[])

    await repository.add(real_estate)

    db_session.refresh.assert_awaited_once_with(real_estate, attribute_names=["photos"])


@pytest.mark.asyncio
async def test_real_estate_repository_add_returns_loaded_photos(db_session: AsyncSession) -> None:
    repository = SqlAlchemyRealEstateRepository(db_session)

    real_estate = await repository.add(RealEstate(name="Apartment", photos=[]))

    assert real_estate.photos == []


@pytest.mark.asyncio
async def test_upload_repository_adds_and_gets_upload(
    db_session: AsyncSession,
    tmp_path: Path,
) -> None:
    repository = SqlAlchemyUploadRepository(db_session)
    image_path = tmp_path / "image.png"
    image_path.write_bytes(b"\x89PNGdata")

    upload = await repository.add(
        Upload(
            original_filename="image.png",
            stored_filename="stored-image.png",
            file_path=str(image_path),
            content_type="image/png",
            size_bytes=8,
        )
    )

    loaded_upload = await repository.get(upload.id)
    missing_upload = await repository.get(upload.id + 1)

    assert loaded_upload is not None
    assert loaded_upload.id == upload.id
    assert loaded_upload.original_filename == "image.png"
    assert missing_upload is None


@pytest.mark.asyncio
async def test_real_estate_repository_lists_and_loads_photos_with_processing_jobs(
    db_session: AsyncSession,
    tmp_path: Path,
) -> None:
    real_estate_repo = SqlAlchemyRealEstateRepository(db_session)
    upload_repo = SqlAlchemyUploadRepository(db_session)
    job_repo = SqlAlchemyImageProcessingJobRepository(db_session)
    older = await real_estate_repo.add(RealEstate(name="Older"))
    newer = await real_estate_repo.add(RealEstate(name="Newer"))
    upload = await upload_repo.add(
        Upload(
            real_estate_id=newer.id,
            original_filename="room.jpg",
            stored_filename="stored-room.jpg",
            file_path=str(tmp_path / "room.jpg"),
            content_type="image/jpeg",
            size_bytes=10,
        )
    )
    job = await job_repo.add(
        ImageProcessingJob(
            upload_id=upload.id,
            state=ImageProcessingState.SUCCEEDED.value,
            provider="openrouter",
            model="openai/gpt-4.1-mini",
            prompt="Describe the image.",
            description="A bright room.",
        )
    )

    loaded = await real_estate_repo.get(newer.id)
    real_estates = await real_estate_repo.list()

    assert loaded is not None
    assert loaded.photos[0].id == upload.id
    assert loaded.photos[0].processing_jobs[0].id == job.id
    assert [real_estate.id for real_estate in real_estates] == [newer.id, older.id]


@pytest.mark.asyncio
async def test_image_processing_job_repository_persists_lists_and_saves_jobs(
    db_session: AsyncSession,
    tmp_path: Path,
) -> None:
    upload_repo = SqlAlchemyUploadRepository(db_session)
    job_repo = SqlAlchemyImageProcessingJobRepository(db_session)
    image_path = tmp_path / "image.png"
    image_path.write_bytes(b"\x89PNGdata")
    upload = await upload_repo.add(
        Upload(
            original_filename="image.png",
            stored_filename="stored-image.png",
            file_path=str(image_path),
            content_type="image/png",
            size_bytes=8,
        )
    )
    now = datetime.now(UTC)
    older = await job_repo.add(
        ImageProcessingJob(
            upload_id=upload.id,
            state=ImageProcessingState.QUEUED.value,
            provider="openrouter",
            model="openai/gpt-4.1-mini",
            prompt="Describe the image.",
            created_at=now - timedelta(minutes=1),
            updated_at=now - timedelta(minutes=1),
        )
    )
    newer = await job_repo.add(
        ImageProcessingJob(
            upload_id=upload.id,
            state=ImageProcessingState.FAILED.value,
            provider="openrouter",
            model="openai/gpt-4.1-mini",
            prompt="Describe the image.",
            error_message="provider error",
            created_at=now,
            updated_at=now,
        )
    )

    loaded_job = await job_repo.get(newer.id)
    missing_job = await job_repo.get(newer.id + older.id + 1)
    loaded_with_upload = await job_repo.get_with_upload(newer.id)
    jobs = await job_repo.list_for_upload(upload.id)
    newer.error_message = "updated provider error"
    saved = await job_repo.save(newer)

    assert loaded_job is not None
    assert loaded_job.id == newer.id
    assert missing_job is None
    assert loaded_with_upload is not None
    assert loaded_with_upload.upload.id == upload.id
    assert [job.id for job in jobs] == [newer.id, older.id]
    assert saved.error_message == "updated provider error"


@pytest.mark.asyncio
async def test_image_processing_job_repository_claims_due_job_only_once(
    db_session: AsyncSession,
    tmp_path: Path,
) -> None:
    upload_repo = SqlAlchemyUploadRepository(db_session)
    job_repo = SqlAlchemyImageProcessingJobRepository(db_session)
    upload = await upload_repo.add(
        Upload(
            original_filename="image.png",
            stored_filename="stored-image.png",
            file_path=str(tmp_path / "image.png"),
            content_type="image/png",
            size_bytes=8,
        )
    )
    now = datetime.now(UTC)
    job = await job_repo.add(
        ImageProcessingJob(
            upload_id=upload.id,
            state=ImageProcessingState.QUEUED.value,
            provider="openrouter",
            model="openai/gpt-4.1-mini",
            prompt="Describe the image.",
            next_attempt_at=now,
        )
    )

    first_claim = await job_repo.claim_due(job.id, now)
    second_claim = await job_repo.claim_due(job.id, now)

    assert first_claim is not None
    assert first_claim.state == ImageProcessingState.PROCESSING.value
    assert first_claim.attempt_count == 1
    assert second_claim is None


@pytest.mark.asyncio
async def test_image_processing_job_repository_resets_stale_jobs_and_lists_due(
    db_session: AsyncSession,
    tmp_path: Path,
) -> None:
    upload_repo = SqlAlchemyUploadRepository(db_session)
    job_repo = SqlAlchemyImageProcessingJobRepository(db_session)
    upload = await upload_repo.add(
        Upload(
            original_filename="image.png",
            stored_filename="stored-image.png",
            file_path=str(tmp_path / "image.png"),
            content_type="image/png",
            size_bytes=8,
        )
    )
    now = datetime.now(UTC)
    stale = await job_repo.add(
        ImageProcessingJob(
            upload_id=upload.id,
            state=ImageProcessingState.PROCESSING.value,
            provider="openrouter",
            model="openai/gpt-4.1-mini",
            prompt="Describe the image.",
            updated_at=now - timedelta(minutes=20),
            next_attempt_at=now - timedelta(minutes=20),
        )
    )
    await job_repo.add(
        ImageProcessingJob(
            upload_id=upload.id,
            state=ImageProcessingState.QUEUED.value,
            provider="openrouter",
            model="openai/gpt-4.1-mini",
            prompt="Describe the image.",
            next_attempt_at=now + timedelta(minutes=5),
        )
    )

    reset_ids = await job_repo.reset_stale(now - timedelta(minutes=10), now)
    due_jobs = await job_repo.list_due(now)

    assert reset_ids == [stale.id]
    assert [job.id for job in due_jobs] == [stale.id]
    assert due_jobs[0].state == ImageProcessingState.QUEUED.value


@pytest.mark.asyncio
async def test_advertisement_repository_returns_ready_latest_normalization_snapshot(
    db_session: AsyncSession,
    tmp_path: Path,
) -> None:
    real_estate_repo = SqlAlchemyRealEstateRepository(db_session)
    upload_repo = SqlAlchemyUploadRepository(db_session)
    image_repo = SqlAlchemyImageProcessingJobRepository(db_session)
    normalization_repo = SqlAlchemyNormalizationJobRepository(db_session)
    advertisement_repo = SqlAlchemyAdvertisementGenerationJobRepository(db_session)
    real_estate = await real_estate_repo.add(RealEstate(name="Apartment"))

    normalization_ids = []
    for index in range(2):
        upload = await upload_repo.add(
            Upload(
                real_estate_id=real_estate.id,
                original_filename=f"room-{index}.jpg",
                stored_filename=f"stored-room-{index}.jpg",
                file_path=str(tmp_path / f"room-{index}.jpg"),
                content_type="image/jpeg",
                size_bytes=10,
            )
        )
        image_job = await image_repo.add(
            ImageProcessingJob(
                upload_id=upload.id,
                state=ImageProcessingState.SUCCEEDED.value,
                provider="openrouter",
                model="model",
                prompt="prompt",
                description="room",
            )
        )
        normalization_job = await normalization_repo.add(
            NormalizationJob(
                image_processing_job_id=image_job.id,
                state=NormalizationState.SUCCEEDED.value,
                provider="openrouter",
                model="model",
                prompt="prompt",
                attributes={
                    "is_real_estate": index == 1,
                    "room_type": "living_room" if index == 1 else None,
                    "visible_features": [],
                    "quality": None,
                    "style": None,
                },
            )
        )
        normalization_ids.append(normalization_job.id)

    snapshot = await advertisement_repo.get_ready_snapshot(real_estate.id)

    assert snapshot is not None
    assert [job.id for job in snapshot] == normalization_ids


@pytest.mark.asyncio
async def test_advertisement_repository_allocates_next_run_for_snapshot(db_session: AsyncSession) -> None:
    real_estate = await SqlAlchemyRealEstateRepository(db_session).add(RealEstate(name="Apartment"))
    repository = SqlAlchemyAdvertisementGenerationJobRepository(db_session)
    now = datetime.now(UTC)

    def job() -> AdvertisementGenerationJob:
        return AdvertisementGenerationJob(
            real_estate_id=real_estate.id,
            state=AdvertisementGenerationState.QUEUED.value,
            normalization_job_ids=[5],
            snapshot_hash="snapshot",
            provider="openrouter",
            model="model",
            prompt="prompt",
            next_attempt_at=now,
        )

    first = await repository.add_next_run(job())
    second = await repository.add_next_run(job())
    automatic = await repository.get_for_snapshot(real_estate.id, "snapshot")

    assert await repository.real_estate_exists(real_estate.id) is True
    assert await repository.real_estate_exists(real_estate.id + 1) is False
    assert first.run_number == 1
    assert second.run_number == 2
    assert automatic is not None
    assert automatic.id == first.id


@pytest.mark.asyncio
async def test_advertisement_repository_serializes_concurrent_run_allocation(db_session: AsyncSession) -> None:
    real_estate = await SqlAlchemyRealEstateRepository(db_session).add(RealEstate(name="Apartment"))
    session_factory = async_sessionmaker(bind=db_session.bind, expire_on_commit=False)
    now = datetime.now(UTC)

    async def add_run() -> int:
        async with session_factory() as session:
            job = await SqlAlchemyAdvertisementGenerationJobRepository(session).add_next_run(
                AdvertisementGenerationJob(
                    real_estate_id=real_estate.id,
                    state=AdvertisementGenerationState.QUEUED.value,
                    normalization_job_ids=[5],
                    snapshot_hash="snapshot",
                    provider="openrouter",
                    model="model",
                    prompt="prompt",
                    next_attempt_at=now,
                )
            )
            return job.run_number

    run_numbers = await asyncio.gather(add_run(), add_run())

    assert sorted(run_numbers) == [1, 2]


@pytest.mark.asyncio
async def test_advertisement_repository_locked_snapshot_blocks_new_processing_job(
    db_session: AsyncSession,
    tmp_path: Path,
) -> None:
    real_estate = await SqlAlchemyRealEstateRepository(db_session).add(RealEstate(name="Apartment"))
    upload = await SqlAlchemyUploadRepository(db_session).add(
        Upload(
            real_estate_id=real_estate.id,
            original_filename="room.jpg",
            stored_filename="stored-room.jpg",
            file_path=str(tmp_path / "room.jpg"),
            content_type="image/jpeg",
            size_bytes=10,
        )
    )
    image_job = await SqlAlchemyImageProcessingJobRepository(db_session).add(
        ImageProcessingJob(
            upload_id=upload.id,
            state=ImageProcessingState.SUCCEEDED.value,
            provider="openrouter",
            model="model",
            prompt="prompt",
            description="room",
        )
    )
    await SqlAlchemyNormalizationJobRepository(db_session).add(
        NormalizationJob(
            image_processing_job_id=image_job.id,
            state=NormalizationState.SUCCEEDED.value,
            provider="openrouter",
            model="model",
            prompt="prompt",
            attributes={"is_real_estate": True, "visible_features": []},
        )
    )
    session_factory = async_sessionmaker(bind=db_session.bind, expire_on_commit=False)

    snapshot = await SqlAlchemyAdvertisementGenerationJobRepository(db_session).get_ready_snapshot(
        real_estate.id,
        lock_uploads=True,
    )
    assert snapshot is not None

    async def add_processing_job() -> None:
        async with session_factory() as session:
            await SqlAlchemyImageProcessingJobRepository(session).add(
                ImageProcessingJob(
                    upload_id=upload.id,
                    state=ImageProcessingState.QUEUED.value,
                    provider="openrouter",
                    model="model",
                    prompt="prompt",
                )
            )

    task = asyncio.create_task(add_processing_job())
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(asyncio.shield(task), timeout=0.1)

    await db_session.commit()
    await task
