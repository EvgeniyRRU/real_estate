from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1.image_processing import get_image_processing_service
from app.core.config import Settings
from app.main import app
from app.models.base import Base
from app.models.image_processing import (
    ImageProcessingJob,
    ImageProcessingState,
)
from app.models.upload import Upload
from app.services.image_processing import (
    ImageProcessingService,
    InvalidImageProcessingTransitionError,
    OpenRouterVLMClient,
)


def test_create_processing_job_for_upload_returns_queued_job() -> None:
    class FakeService:
        def create_job(self, upload_id: int) -> dict:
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
        response = TestClient(app).post("/api/v1/uploads/7/processing-jobs")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["state"] == "queued"
    assert response.json()["upload_id"] == 7


def test_create_processing_job_for_missing_upload_returns_404() -> None:
    class FakeService:
        def create_job(self, upload_id: int) -> None:
            assert upload_id == 404
            return None

    app.dependency_overrides[get_image_processing_service] = lambda: FakeService()
    try:
        response = TestClient(app).post("/api/v1/uploads/404/processing-jobs")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json() == {"detail": "Upload not found"}


def test_list_processing_jobs_for_upload_returns_newest_first() -> None:
    class FakeService:
        def list_jobs_for_upload(self, upload_id: int) -> list[dict]:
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
        response = TestClient(app).get("/api/v1/uploads/7/processing-jobs")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert [job["id"] for job in response.json()] == [12, 11]


def test_read_missing_processing_job_returns_404() -> None:
    class FakeService:
        def get_job(self, job_id: int) -> None:
            assert job_id == 999
            return None

    app.dependency_overrides[get_image_processing_service] = lambda: FakeService()
    try:
        response = TestClient(app).get("/api/v1/processing-jobs/999")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json() == {"detail": "Processing job not found"}


@pytest.fixture()
def db_session(tmp_path: Path) -> Session:
    engine = create_engine(f"sqlite:///{tmp_path / 'test.sqlite3'}")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine)


def create_upload(db: Session, tmp_path: Path) -> Upload:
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
    db.commit()
    db.refresh(upload)
    return upload


def test_processing_service_creates_queued_jobs_for_existing_upload(
    db_session: Session,
    tmp_path: Path,
) -> None:
    upload = create_upload(db_session, tmp_path)
    service = ImageProcessingService(
        db=db_session,
        settings=Settings(
            DATABASE_URL="sqlite:///unused",
            OPENROUTER_VLM_MODEL="openai/gpt-4.1-mini",
            VLM_DESCRIPTION_PROMPT="Describe the image.",
        ),
    )

    first = service.create_job(upload.id)
    second = service.create_job(upload.id)

    assert first is not None
    assert second is not None
    assert first.state == ImageProcessingState.QUEUED.value
    assert second.state == ImageProcessingState.QUEUED.value
    assert first.upload_id == second.upload_id == upload.id
    assert first.id != second.id


def test_processing_service_rejects_invalid_transition(
    db_session: Session,
    tmp_path: Path,
) -> None:
    upload = create_upload(db_session, tmp_path)
    service = ImageProcessingService(
        db=db_session,
        settings=Settings(DATABASE_URL="sqlite:///unused"),
    )
    job = service.create_job(upload.id)
    assert job is not None

    with pytest.raises(InvalidImageProcessingTransitionError):
        service.mark_succeeded(
            job=job,
            description="A small image.",
            raw_response={"ok": True},
        )


def test_processing_service_runs_queued_job_with_vlm_client(
    db_session: Session,
    tmp_path: Path,
) -> None:
    class FakeVLMClient:
        def describe_image(self, image_path: Path, content_type: str) -> tuple[str, dict]:
            assert image_path.read_bytes() == b"\x89PNGdata"
            assert content_type == "image/png"
            return "A tiny PNG image.", {"choices": [{"message": {"content": "A tiny PNG image."}}]}

    upload = create_upload(db_session, tmp_path)
    service = ImageProcessingService(
        db=db_session,
        settings=Settings(DATABASE_URL="sqlite:///unused"),
        vlm_client=FakeVLMClient(),
    )
    job = service.create_job(upload.id)
    assert job is not None

    processed = service.process_job(job.id)

    assert processed is not None
    assert processed.state == ImageProcessingState.SUCCEEDED.value
    assert processed.description == "A tiny PNG image."
    assert processed.raw_response == {"choices": [{"message": {"content": "A tiny PNG image."}}]}
    assert processed.started_at is not None
    assert processed.completed_at is not None


def test_openrouter_vlm_client_sends_base64_image_and_extracts_description(
    tmp_path: Path,
) -> None:
    captured: dict = {}

    class FakeHTTPClient:
        def post(self, url: str, headers: dict, json: dict, timeout: float):
            captured["url"] = url
            captured["headers"] = headers
            captured["json"] = json
            captured["timeout"] = timeout

            class FakeResponse:
                def raise_for_status(self) -> None:
                    return None

                def json(self) -> dict:
                    return {"choices": [{"message": {"content": "A red square."}}]}

            return FakeResponse()

    image_path = tmp_path / "square.png"
    image_path.write_bytes(b"\x89PNGdata")
    client = OpenRouterVLMClient(
        settings=Settings(
            DATABASE_URL="sqlite:///unused",
            OPENROUTER_API_KEY="test-key",
            OPENROUTER_BASE_URL="https://openrouter.ai/api/v1",
            OPENROUTER_VLM_MODEL="openai/gpt-4.1-mini",
            VLM_DESCRIPTION_PROMPT="Describe the image.",
        ),
        http_client=FakeHTTPClient(),
    )

    description, raw_response = client.describe_image(image_path, "image/png")

    assert description == "A red square."
    assert raw_response == {"choices": [{"message": {"content": "A red square."}}]}
    assert captured["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer test-key"
    assert captured["json"]["model"] == "openai/gpt-4.1-mini"
    assert captured["json"]["messages"][0]["content"][0]["text"] == "Describe the image."
    image_url = captured["json"]["messages"][0]["content"][1]["image_url"]["url"]
    assert image_url.startswith("data:image/png;base64,")
