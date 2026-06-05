from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v1.image_processing import get_image_processing_service
from app.core.config import Settings
from app.main import app
from app.models.base import Base
from app.models.image_processing import (
    ImageProcessingJob,
    ImageProcessingState,
)
from app.models.upload import Upload
from app.repositories.image_processing import SqlAlchemyImageProcessingJobRepository
from app.repositories.uploads import SqlAlchemyUploadRepository
from app.services.image_processing import (
    ImageProcessingService,
    InvalidImageProcessingTransitionError,
)
from app.services.vlm import OpenRouterVLMClient


DUMMY_DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/unused"


@pytest.mark.asyncio
async def test_create_processing_job_for_upload_returns_queued_job() -> None:
    class FakeService:
        async def create_job(self, upload_id: int) -> dict:
            assert upload_id == 7
            return {
                "id": 11,
                "upload_id": 7,
                "state": "queued",
                "provider": "openrouter",
                "model": "openai/gpt-4.1-mini",
                "prompt": "Describe the image.",
                "description": None,
                "raw_response": None,
                "error_message": None,
                "created_at": "2026-05-30T00:00:00Z",
                "updated_at": "2026-05-30T00:00:00Z",
                "started_at": None,
                "completed_at": None,
            }

    app.dependency_overrides[get_image_processing_service] = lambda: FakeService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.post("/api/v1/uploads/7/processing-jobs")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["state"] == "queued"
    assert response.json()["upload_id"] == 7


@pytest.mark.asyncio
async def test_create_processing_job_for_missing_upload_returns_404() -> None:
    class FakeService:
        async def create_job(self, upload_id: int) -> None:
            assert upload_id == 404
            return None

    app.dependency_overrides[get_image_processing_service] = lambda: FakeService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.post("/api/v1/uploads/404/processing-jobs")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json() == {"detail": "Upload not found"}


@pytest.mark.asyncio
async def test_list_processing_jobs_for_upload_returns_newest_first() -> None:
    class FakeService:
        async def list_jobs_for_upload(self, upload_id: int) -> list[dict]:
            assert upload_id == 7
            return [
                {
                    "id": 12,
                    "upload_id": 7,
                    "state": "failed",
                    "provider": "openrouter",
                    "model": "openai/gpt-4.1-mini",
                    "prompt": "Describe the image.",
                    "description": None,
                    "raw_response": None,
                    "error_message": "provider error",
                    "created_at": "2026-05-30T00:01:00Z",
                    "updated_at": "2026-05-30T00:02:00Z",
                    "started_at": "2026-05-30T00:01:00Z",
                    "completed_at": "2026-05-30T00:02:00Z",
                },
                {
                    "id": 11,
                    "upload_id": 7,
                    "state": "queued",
                    "provider": "openrouter",
                    "model": "openai/gpt-4.1-mini",
                    "prompt": "Describe the image.",
                    "description": None,
                    "raw_response": None,
                    "error_message": None,
                    "created_at": "2026-05-30T00:00:00Z",
                    "updated_at": "2026-05-30T00:00:00Z",
                    "started_at": None,
                    "completed_at": None,
                },
            ]

    app.dependency_overrides[get_image_processing_service] = lambda: FakeService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.get("/api/v1/uploads/7/processing-jobs")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert [job["id"] for job in response.json()] == [12, 11]


@pytest.mark.asyncio
async def test_read_missing_processing_job_returns_404() -> None:
    class FakeService:
        async def get_job(self, job_id: int) -> None:
            assert job_id == 999
            return None

    app.dependency_overrides[get_image_processing_service] = lambda: FakeService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.get("/api/v1/processing-jobs/999")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json() == {"detail": "Processing job not found"}


@pytest_asyncio.fixture()
async def db_session(postgres_database_url: str) -> AsyncGenerator[AsyncSession]:
    engine = create_async_engine(postgres_database_url)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            yield session
    finally:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
        await engine.dispose()


async def create_upload(db: AsyncSession, tmp_path: Path) -> Upload:
    image_path = tmp_path / "image.png"
    image_path.write_bytes(b"\x89PNGdata")
    upload = Upload(
        original_filename="image.png",
        stored_filename="stored-image.png",
        file_path=str(image_path),
        content_type="image/png",
        size_bytes=8,
    )
    db.add(upload)
    await db.commit()
    await db.refresh(upload)
    return upload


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

    class FakeUploadRepository:
        async def get(self, upload_id: int) -> Upload | None:
            return upload if upload_id == upload.id else None

    class FakeJobRepository:
        def __init__(self) -> None:
            self.next_id = 1

        async def add(self, job: ImageProcessingJob) -> ImageProcessingJob:
            job.id = self.next_id
            self.next_id += 1
            return job

    service = ImageProcessingService(
        uploads=FakeUploadRepository(),
        jobs=FakeJobRepository(),
        settings=Settings(
            DATABASE_URL=DUMMY_DATABASE_URL,
            OPENROUTER_VLM_MODEL="openai/gpt-4.1-mini",
            VLM_DESCRIPTION_PROMPT="Describe the image.",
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

    class FakeUploadRepository:
        async def get(self, upload_id: int) -> Upload | None:
            return upload if upload_id == upload.id else None

    class FakeJobRepository:
        async def add(self, job: ImageProcessingJob) -> ImageProcessingJob:
            job.id = 1
            return job

        async def save(self, job: ImageProcessingJob) -> ImageProcessingJob:
            return job

    service = ImageProcessingService(
        uploads=FakeUploadRepository(),
        jobs=FakeJobRepository(),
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

    class FakeUploadRepository:
        async def get(self, upload_id: int) -> Upload | None:
            return upload if upload_id == upload.id else None

    class FakeJobRepository:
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
        uploads=FakeUploadRepository(),
        jobs=FakeJobRepository(),
        settings=Settings(DATABASE_URL=DUMMY_DATABASE_URL),
        vlm_client=FakeVLMClient(),
    )
    job = await service.create_job(upload.id)
    assert job is not None

    processed = await service.process_job(job.id)

    assert processed is not None
    assert processed.state == ImageProcessingState.SUCCEEDED.value
    assert processed.description == "A tiny PNG image."
    assert processed.raw_response == {"choices": [{"message": {"content": "A tiny PNG image."}}]}
    assert processed.started_at is not None
    assert processed.completed_at is not None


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

    class FakeUploadRepository:
        async def get(self, upload_id: int) -> Upload | None:
            return upload if upload_id == upload.id else None

    class FakeJobRepository:
        async def get_with_upload(self, job_id: int) -> ImageProcessingJob | None:
            return job if job_id == job.id else None

        async def save(self, saved_job: ImageProcessingJob) -> ImageProcessingJob:
            return saved_job

    service = ImageProcessingService(
        uploads=FakeUploadRepository(),
        jobs=FakeJobRepository(),
        settings=Settings(DATABASE_URL=DUMMY_DATABASE_URL),
        vlm_client=FakeVLMClient(),
    )

    processed = await service.process_job(job.id)

    assert processed is not None
    assert processed.state == ImageProcessingState.FAILED.value
    assert processed.error_message == "provider unavailable"
    assert processed.completed_at is not None


@pytest.mark.asyncio
async def test_processing_service_returns_none_when_upload_is_missing() -> None:
    class FakeUploadRepository:
        async def get(self, upload_id: int) -> None:
            return None

    class FakeJobRepository:
        async def add(self, job: ImageProcessingJob) -> ImageProcessingJob:
            pytest.fail("jobs should not be persisted when upload is missing")

    service = ImageProcessingService(
        uploads=FakeUploadRepository(),
        jobs=FakeJobRepository(),
        settings=Settings(DATABASE_URL=DUMMY_DATABASE_URL),
    )

    assert await service.create_job(404) is None


@pytest.mark.asyncio
async def test_processing_service_lists_none_when_upload_is_missing() -> None:
    class FakeUploadRepository:
        async def get(self, upload_id: int) -> None:
            return None

    class FakeJobRepository:
        async def list_for_upload(self, upload_id: int) -> list[ImageProcessingJob]:
            pytest.fail("jobs should not be listed when upload is missing")

    service = ImageProcessingService(
        uploads=FakeUploadRepository(),
        jobs=FakeJobRepository(),
        settings=Settings(DATABASE_URL=DUMMY_DATABASE_URL),
    )

    assert await service.list_jobs_for_upload(404) is None


@pytest.mark.asyncio
async def test_sqlalchemy_repositories_persist_and_list_jobs_newest_first(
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

    loaded_upload = await upload_repo.get(upload.id)
    loaded_job = await job_repo.get(newer.id)
    loaded_with_upload = await job_repo.get_with_upload(newer.id)
    jobs = await job_repo.list_for_upload(upload.id)

    assert loaded_upload is not None
    assert loaded_upload.id == upload.id
    assert loaded_job is not None
    assert loaded_job.id == newer.id
    assert loaded_with_upload is not None
    assert loaded_with_upload.upload.id == upload.id
    assert [job.id for job in jobs] == [newer.id, older.id]


@pytest.mark.asyncio
async def test_openrouter_vlm_client_sends_base64_image_and_extracts_description(
    tmp_path: Path,
) -> None:
    captured: dict = {}

    class FakeCompletion:
        choices = [type("Choice", (), {"message": type("Message", (), {"content": "A red square."})()})()]

        def model_dump(self, mode: str) -> dict:
            captured["model_dump_mode"] = mode
            return {"choices": [{"message": {"content": "A red square."}}]}

    class FakeCompletions:
        async def create(self, model: str, messages: list[dict]):
            captured["model"] = model
            captured["messages"] = messages
            return FakeCompletion()

    class FakeOpenAIClient:
        chat = type("Chat", (), {"completions": FakeCompletions()})()

    image_path = tmp_path / "square.png"
    image_path.write_bytes(b"\x89PNGdata")
    client = OpenRouterVLMClient(
        settings=Settings(
            DATABASE_URL=DUMMY_DATABASE_URL,
            OPENROUTER_API_KEY="test-key",
            OPENROUTER_BASE_URL="https://openrouter.ai/api/v1",
            OPENROUTER_VLM_MODEL="openai/gpt-4.1-mini",
            VLM_DESCRIPTION_PROMPT="Describe the image.",
        ),
        openai_client=FakeOpenAIClient(),
    )

    description, raw_response = await client.describe_image(image_path, "image/png")

    assert description == "A red square."
    assert raw_response == {"choices": [{"message": {"content": "A red square."}}]}
    assert captured["model"] == "openai/gpt-4.1-mini"
    assert captured["model_dump_mode"] == "json"
    assert captured["messages"][0]["content"][0]["text"] == "Describe the image."
    image_url = captured["messages"][0]["content"][1]["image_url"]["url"]
    assert image_url.startswith("data:image/png;base64,")
