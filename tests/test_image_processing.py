import pytest
from httpx import ASGITransport, AsyncClient

from app.api.v1.image_processing import get_image_processing_service
from app.main import app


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
                "attempt_count": 0,
                "max_attempts": 3,
                "next_attempt_at": "2026-05-30T00:00:00Z",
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
                    "attempt_count": 1,
                    "max_attempts": 3,
                    "next_attempt_at": "2026-05-30T00:01:00Z",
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
                    "attempt_count": 0,
                    "max_attempts": 3,
                    "next_attempt_at": "2026-05-30T00:00:00Z",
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
async def test_list_processing_jobs_for_missing_upload_returns_404() -> None:
    class FakeService:
        async def list_jobs_for_upload(self, upload_id: int) -> None:
            assert upload_id == 404
            return None

    app.dependency_overrides[get_image_processing_service] = lambda: FakeService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.get("/api/v1/uploads/404/processing-jobs")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json() == {"detail": "Upload not found"}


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
