from datetime import UTC, datetime
from pathlib import Path

import pytest
from structlog.testing import capture_logs

from app.core.config import Settings
from app.models.image_processing import ImageProcessingJob, ImageProcessingState
from app.models.upload import Upload
from app.repositories.image_processing import AbstractImageProcessingJobRepository
from app.repositories.uploads import AbstractUploadRepository
from app.services.image_processing import (
    ImageProcessingService,
    InvalidImageProcessingTransitionError,
)
from app.services.vlm import TransientVLMError


DUMMY_DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/unused"


class FailingUploadRepository(AbstractUploadRepository):
    async def _add(self, upload: Upload) -> Upload:
        pytest.fail("unexpected upload repository add")

    async def _get(self, upload_id: int) -> Upload | None:
        pytest.fail("unexpected upload repository get")


class FailingJobRepository(AbstractImageProcessingJobRepository):
    async def _add(self, job: ImageProcessingJob) -> ImageProcessingJob:
        pytest.fail("unexpected job repository add")

    async def _get(self, job_id: int) -> ImageProcessingJob | None:
        pytest.fail("unexpected job repository get")

    async def _get_with_upload(self, job_id: int) -> ImageProcessingJob | None:
        pytest.fail("unexpected job repository get_with_upload")

    async def _list_for_upload(self, upload_id: int) -> list[ImageProcessingJob]:
        pytest.fail("unexpected job repository list_for_upload")

    async def _save(self, job: ImageProcessingJob) -> ImageProcessingJob:
        pytest.fail("unexpected job repository save")


@pytest.mark.asyncio
async def test_processing_service_creates_queued_jobs_for_existing_upload(
    tmp_path: Path,
) -> None:
    upload = Upload(
        id=7,
        original_filename="image.png",
        stored_filename="stored-image.png",
        file_path=str(tmp_path / "image.png"),
        content_type="image/png",
        size_bytes=8,
    )

    class FakeUploadRepository(FailingUploadRepository):
        async def get(self, upload_id: int) -> Upload | None:
            return upload if upload_id == upload.id else None

    class FakeJobRepository(FailingJobRepository):
        def __init__(self) -> None:
            self.next_id = 1

        async def add(self, job: ImageProcessingJob) -> ImageProcessingJob:
            job.id = self.next_id
            self.next_id += 1
            return job

    prompt_path = tmp_path / "prompt.md"
    prompt_path.write_text("Describe the image.", encoding="utf-8")
    service = ImageProcessingService(
        uploads_repo=FakeUploadRepository(),
        jobs_repo=FakeJobRepository(),
        settings=Settings(
            DATABASE_URL=DUMMY_DATABASE_URL,
            OPENROUTER_VLM_MODEL="openai/gpt-4.1-mini",
            VLM_DESCRIPTION_PROMPT_PATH=prompt_path,
        ),
    )

    first = await service.create_job(upload.id)
    second = await service.create_job(upload.id)

    assert first is not None
    assert second is not None
    assert first.state == ImageProcessingState.QUEUED.value
    assert second.state == ImageProcessingState.QUEUED.value
    assert first.upload_id == second.upload_id == upload.id
    assert first.id != second.id
    assert first.prompt == second.prompt == "Describe the image."
    assert first.attempt_count == second.attempt_count == 0
    assert first.max_attempts == second.max_attempts == 3
    assert first.next_attempt_at is not None


@pytest.mark.asyncio
async def test_processing_service_dispatches_created_job_best_effort(tmp_path: Path) -> None:
    upload = Upload(
        id=7,
        original_filename="image.png",
        stored_filename="stored-image.png",
        file_path=str(tmp_path / "image.png"),
        content_type="image/png",
        size_bytes=8,
    )

    class FakeUploadRepository(FailingUploadRepository):
        async def get(self, upload_id: int) -> Upload | None:
            return upload

    class FakeJobRepository(FailingJobRepository):
        async def add(self, job: ImageProcessingJob) -> ImageProcessingJob:
            job.id = 11
            return job

    class FakeDispatcher:
        def __init__(self, should_fail: bool = False) -> None:
            self.job_ids: list[int] = []
            self.should_fail = should_fail

        async def dispatch(self, job_id: int) -> None:
            self.job_ids.append(job_id)
            if self.should_fail:
                raise RuntimeError("redis unavailable")

    successful_dispatcher = FakeDispatcher()
    failed_dispatcher = FakeDispatcher(should_fail=True)
    successful_service = ImageProcessingService(
        uploads_repo=FakeUploadRepository(),
        jobs_repo=FakeJobRepository(),
        settings=Settings(DATABASE_URL=DUMMY_DATABASE_URL),
        dispatcher=successful_dispatcher,
    )
    failed_service = ImageProcessingService(
        uploads_repo=FakeUploadRepository(),
        jobs_repo=FakeJobRepository(),
        settings=Settings(DATABASE_URL=DUMMY_DATABASE_URL),
        dispatcher=failed_dispatcher,
    )

    successful_job = await successful_service.create_job(upload.id)
    failed_job = await failed_service.create_job(upload.id)

    assert successful_job is not None
    assert failed_job is not None
    assert successful_dispatcher.job_ids == [11]
    assert failed_dispatcher.job_ids == [11]
    assert failed_job.state == ImageProcessingState.QUEUED.value


@pytest.mark.asyncio
async def test_processing_service_rejects_invalid_transition(
    tmp_path: Path,
) -> None:
    upload = Upload(
        id=7,
        original_filename="image.png",
        stored_filename="stored-image.png",
        file_path=str(tmp_path / "image.png"),
        content_type="image/png",
        size_bytes=8,
    )

    class FakeUploadRepository(FailingUploadRepository):
        async def get(self, upload_id: int) -> Upload | None:
            return upload if upload_id == upload.id else None

    class FakeJobRepository(FailingJobRepository):
        async def add(self, job: ImageProcessingJob) -> ImageProcessingJob:
            job.id = 1
            return job

        async def save(self, job: ImageProcessingJob) -> ImageProcessingJob:
            return job

    service = ImageProcessingService(
        uploads_repo=FakeUploadRepository(),
        jobs_repo=FakeJobRepository(),
        settings=Settings(DATABASE_URL=DUMMY_DATABASE_URL),
    )
    job = await service.create_job(upload.id)
    assert job is not None

    with pytest.raises(InvalidImageProcessingTransitionError):
        await service.mark_succeeded(
            job=job,
            description="A small image.",
            raw_response={"ok": True},
        )


@pytest.mark.asyncio
async def test_processing_service_runs_queued_job_with_vlm_client(
    tmp_path: Path,
) -> None:
    class FakeVLMClient:
        async def describe_image(self, image_path: Path, content_type: str) -> tuple[str, dict]:
            assert image_path.read_bytes() == b"\x89PNGdata"
            assert content_type == "image/png"
            return "A tiny PNG image.", {"choices": [{"message": {"content": "A tiny PNG image."}}]}

    image_path = tmp_path / "image.png"
    image_path.write_bytes(b"\x89PNGdata")
    upload = Upload(
        id=7,
        original_filename="image.png",
        stored_filename="stored-image.png",
        file_path=str(image_path),
        content_type="image/png",
        size_bytes=8,
    )

    class FakeUploadRepository(FailingUploadRepository):
        async def get(self, upload_id: int) -> Upload | None:
            return upload if upload_id == upload.id else None

    class FakeJobRepository(FailingJobRepository):
        def __init__(self) -> None:
            self.job: ImageProcessingJob | None = None

        async def add(self, job: ImageProcessingJob) -> ImageProcessingJob:
            job.id = 1
            job.upload = upload
            self.job = job
            return job

        async def get_with_upload(self, job_id: int) -> ImageProcessingJob | None:
            if self.job is None or job_id != self.job.id:
                return None
            self.job.upload = upload
            return self.job

        async def save(self, job: ImageProcessingJob) -> ImageProcessingJob:
            self.job = job
            return job

    service = ImageProcessingService(
        uploads_repo=FakeUploadRepository(),
        jobs_repo=FakeJobRepository(),
        settings=Settings(DATABASE_URL=DUMMY_DATABASE_URL),
        vlm_client=FakeVLMClient(),
    )
    job = await service.create_job(upload.id)
    assert job is not None

    with capture_logs() as logs:
        processed = await service.process_job(job.id)

    assert processed is not None
    assert processed.state == ImageProcessingState.SUCCEEDED.value
    assert processed.description == "A tiny PNG image."
    assert processed.raw_response == {"choices": [{"message": {"content": "A tiny PNG image."}}]}
    assert processed.started_at is not None
    assert processed.completed_at is not None
    assert [record["event"] for record in logs] == [
        "image_processing_started",
        "image_processing_succeeded",
    ]
    assert all(record["job_id"] == job.id for record in logs)
    assert all(record["upload_id"] == upload.id for record in logs)


@pytest.mark.asyncio
async def test_processing_service_marks_job_failed_when_vlm_client_raises(tmp_path: Path) -> None:
    class FakeVLMClient:
        async def describe_image(self, image_path: Path, content_type: str) -> tuple[str, dict]:
            error_message = "provider unavailable"
            raise RuntimeError(error_message)

    image_path = tmp_path / "image.png"
    image_path.write_bytes(b"\x89PNGdata")
    upload = Upload(
        id=7,
        original_filename="image.png",
        stored_filename="stored-image.png",
        file_path=str(image_path),
        content_type="image/png",
        size_bytes=8,
    )
    job = ImageProcessingJob(
        id=11,
        upload_id=upload.id,
        state=ImageProcessingState.QUEUED.value,
        provider="openrouter",
        model="openai/gpt-4.1-mini",
        prompt="Describe the image.",
    )
    job.upload = upload

    class FakeUploadRepository(FailingUploadRepository):
        async def get(self, upload_id: int) -> Upload | None:
            return upload if upload_id == upload.id else None

    class FakeJobRepository(FailingJobRepository):
        async def get_with_upload(self, job_id: int) -> ImageProcessingJob | None:
            return job if job_id == job.id else None

        async def save(self, job: ImageProcessingJob) -> ImageProcessingJob:
            return job

    service = ImageProcessingService(
        uploads_repo=FakeUploadRepository(),
        jobs_repo=FakeJobRepository(),
        settings=Settings(DATABASE_URL=DUMMY_DATABASE_URL),
        vlm_client=FakeVLMClient(),
    )

    processed = await service.process_job(job.id)

    assert processed is not None
    assert processed.state == ImageProcessingState.FAILED.value
    assert processed.error_message == "provider unavailable"
    assert processed.completed_at is not None


@pytest.mark.asyncio
async def test_processing_service_requeues_transient_failure_when_attempts_remain(tmp_path: Path) -> None:
    class FakeVLMClient:
        async def describe_image(self, image_path: Path, content_type: str) -> tuple[str, dict]:
            raise TransientVLMError("provider unavailable")

    image_path = tmp_path / "image.png"
    image_path.write_bytes(b"\x89PNGdata")
    upload = Upload(
        id=7,
        original_filename="image.png",
        stored_filename="stored-image.png",
        file_path=str(image_path),
        content_type="image/png",
        size_bytes=8,
    )
    job = ImageProcessingJob(
        id=11,
        upload_id=upload.id,
        state=ImageProcessingState.QUEUED.value,
        provider="openrouter",
        model="openai/gpt-4.1-mini",
        prompt="Describe the image.",
        attempt_count=0,
        max_attempts=3,
        next_attempt_at=datetime.now(UTC),
    )
    job.upload = upload

    class FakeUploadRepository(FailingUploadRepository):
        async def get(self, upload_id: int) -> Upload | None:
            return upload

    class FakeJobRepository(FailingJobRepository):
        async def claim_due(self, job_id: int, now: datetime) -> ImageProcessingJob | None:
            job.state = ImageProcessingState.PROCESSING.value
            job.attempt_count += 1
            return job

        async def save(self, job: ImageProcessingJob) -> ImageProcessingJob:
            return job

    service = ImageProcessingService(
        uploads_repo=FakeUploadRepository(),
        jobs_repo=FakeJobRepository(),
        settings=Settings(DATABASE_URL=DUMMY_DATABASE_URL),
        vlm_client=FakeVLMClient(),
    )

    processed = await service.process_job(job.id)

    assert processed is not None
    assert processed.state == ImageProcessingState.QUEUED.value
    assert processed.attempt_count == 1
    assert processed.error_message == "provider unavailable"
    assert processed.next_attempt_at > datetime.now(UTC)
    assert processed.completed_at is None


@pytest.mark.asyncio
async def test_processing_service_returns_none_when_upload_is_missing() -> None:
    class FakeUploadRepository(FailingUploadRepository):
        async def get(self, upload_id: int) -> None:
            return None

    class FakeJobRepository(FailingJobRepository):
        async def add(self, job: ImageProcessingJob) -> ImageProcessingJob:
            pytest.fail("jobs should not be persisted when upload is missing")

    service = ImageProcessingService(
        uploads_repo=FakeUploadRepository(),
        jobs_repo=FakeJobRepository(),
        settings=Settings(DATABASE_URL=DUMMY_DATABASE_URL),
    )

    assert await service.create_job(404) is None


@pytest.mark.asyncio
async def test_processing_service_lists_none_when_upload_is_missing() -> None:
    class FakeUploadRepository(FailingUploadRepository):
        async def get(self, upload_id: int) -> None:
            return None

    class FakeJobRepository(FailingJobRepository):
        async def list_for_upload(self, upload_id: int) -> list[ImageProcessingJob]:
            pytest.fail("jobs should not be listed when upload is missing")

    service = ImageProcessingService(
        uploads_repo=FakeUploadRepository(),
        jobs_repo=FakeJobRepository(),
        settings=Settings(DATABASE_URL=DUMMY_DATABASE_URL),
    )

    assert await service.list_jobs_for_upload(404) is None
