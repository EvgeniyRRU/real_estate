from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.image_processing import ImageProcessingJob, ImageProcessingState
from app.models.upload import Upload
from app.repositories.image_processing import SqlAlchemyImageProcessingJobRepository
from app.repositories.uploads import SqlAlchemyUploadRepository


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
