import pytest
from httpx import ASGITransport, AsyncClient

from app.api.v1.normalization import get_normalization_service
from app.api.v1.real_estates import get_real_estate_service
from app.main import app

NOW = "2026-06-09T00:00:00Z"


@pytest.mark.asyncio
async def test_read_normalization_job_returns_diagnostics() -> None:
    class FakeService:
        async def get_job(self, job_id: int):
            assert job_id == 4
            return {
                "id": 4,
                "image_processing_job_id": 12,
                "state": "succeeded",
                "provider": "openrouter",
                "model": "model",
                "prompt": "prompt",
                "attributes": {
                    "is_real_estate": True,
                    "room_type": "living_room",
                    "visible_features": ["диван"],
                    "quality": "standard",
                    "style": "modern",
                },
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

    app.dependency_overrides[get_normalization_service] = lambda: FakeService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.get("/api/v1/normalization-jobs/4")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["attributes"]["is_real_estate"] is True
    assert response.json()["attributes"]["quality"] == "standard"
    assert response.json()["raw_response"] == {"audit": True}


@pytest.mark.asyncio
async def test_real_estate_processing_results_exposes_attributes_without_raw_response() -> None:
    class FakeService:
        async def get_processing_results(self, real_estate_id: int):
            assert real_estate_id == 7
            return [
                {
                    "upload_id": 11,
                    "original_filename": "room.jpg",
                    "image_processing_job_id": 12,
                    "image_processing_state": "succeeded",
                    "description": "A modern room.",
                    "normalization_job_id": 4,
                    "normalization_state": "succeeded",
                    "normalization_error": None,
                    "attributes": {
                        "is_real_estate": True,
                        "room_type": "living_room",
                        "visible_features": ["диван"],
                        "quality": "standard",
                        "style": "modern",
                    },
                }
            ]

    app.dependency_overrides[get_real_estate_service] = lambda: FakeService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.get("/api/v1/real-estates/7/processing-results")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()[0]["attributes"]["is_real_estate"] is True
    assert response.json()[0]["attributes"]["room_type"] == "living_room"
    assert "raw_response" not in response.json()[0]
