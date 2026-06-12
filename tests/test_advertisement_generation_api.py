import pytest
from httpx import ASGITransport, AsyncClient

from app.api.v1.advertisement_generation import get_advertisement_generation_service
from app.main import app


NOW = "2026-06-12T00:00:00Z"


@pytest.mark.asyncio
async def test_read_advertisement_generation_job_returns_diagnostics() -> None:
    class FakeService:
        async def get_job(self, job_id: int):
            assert job_id == 8
            return {
                "id": 8,
                "real_estate_id": 7,
                "state": "succeeded",
                "normalization_job_ids": [4],
                "snapshot_hash": "abc",
                "provider": "openrouter",
                "model": "model",
                "prompt": "prompt",
                "description": "Final ad",
                "raw_response": {"audit": True},
                "error_message": None,
                "created_at": NOW,
                "updated_at": NOW,
                "started_at": NOW,
                "completed_at": NOW,
                "attempt_count": 1,
                "max_attempts": 3,
                "next_attempt_at": NOW,
            }

    app.dependency_overrides[get_advertisement_generation_service] = lambda: FakeService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.get("/api/v1/advertisement-generation-jobs/8")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["description"] == "Final ad"
    assert response.json()["normalization_job_ids"] == [4]
