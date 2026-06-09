from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.v1.real_estates import get_real_estate_service
from app.main import app
from app.services.real_estates import UnsupportedRealEstatePhotoError


NOW = "2026-06-08T00:00:00Z"


def summary(real_estate_id: int = 7) -> dict:
    return {
        "id": real_estate_id,
        "name": "Apartment",
        "status": "empty",
        "photo_count": 0,
        "processing_count": 0,
        "succeeded_count": 0,
        "failed_count": 0,
        "created_at": NOW,
        "updated_at": NOW,
    }


@pytest.mark.asyncio
async def test_create_and_list_real_estates() -> None:
    class FakeService:
        async def create(self, name: str) -> dict:
            assert name == "Apartment"
            return summary()

        async def list(self) -> list[dict]:
            return [summary(8), summary(7)]

    app.dependency_overrides[get_real_estate_service] = lambda: FakeService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            create_response = await client.post("/api/v1/real-estates", json={"name": "Apartment"})
            list_response = await client.get("/api/v1/real-estates")
    finally:
        app.dependency_overrides.clear()

    assert create_response.status_code == 201
    assert create_response.json()["status"] == "empty"
    assert list_response.status_code == 200
    assert [item["id"] for item in list_response.json()] == [8, 7]


@pytest.mark.asyncio
async def test_read_real_estate_returns_photos_with_latest_processing_result() -> None:
    class FakeService:
        async def get(self, real_estate_id: int) -> dict | None:
            assert real_estate_id == 7
            return {
                **summary(),
                "status": "completed",
                "photo_count": 1,
                "succeeded_count": 1,
                "photos": [
                    {
                        "upload": {
                            "id": 11,
                            "original_filename": "room.jpg",
                            "stored_filename": "stored-room.jpg",
                            "file_path": "/tmp/stored-room.jpg",
                            "content_type": "image/jpeg",
                            "size_bytes": 10,
                            "created_at": NOW,
                        },
                        "latest_processing_job": {
                            "id": 13,
                            "upload_id": 11,
                            "state": "succeeded",
                            "provider": "openrouter",
                            "model": "openai/gpt-4.1-mini",
                            "prompt": "Describe the image.",
                            "description": "A bright room.",
                            "raw_response": None,
                            "error_message": None,
                            "created_at": NOW,
                            "updated_at": NOW,
                            "started_at": NOW,
                            "completed_at": NOW,
                            "attempt_count": 1,
                            "max_attempts": 3,
                            "next_attempt_at": NOW,
                        },
                    }
                ],
            }

    app.dependency_overrides[get_real_estate_service] = lambda: FakeService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.get("/api/v1/real-estates/7")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["photos"][0]["latest_processing_job"]["description"] == "A bright room."


@pytest.mark.asyncio
async def test_list_real_estate_processing_results_returns_structured_results() -> None:
    class FakeService:
        async def list_processing_results(self, real_estate_id: int) -> list[dict]:
            assert real_estate_id == 7
            return [
                {
                    "upload_id": 11,
                    "processing_job_id": 13,
                    "description": "A bright room.",
                    "attributes": {
                        "is_real_estate": True,
                        "room_type": "bedroom",
                        "furniture": "bed, side table",
                        "quality": "modern",
                        "details": "wooden floor, white walls",
                    },
                    "raw_response": {"must": "be filtered"},
                }
            ]

    app.dependency_overrides[get_real_estate_service] = lambda: FakeService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.get("/api/v1/real-estates/7/processing-results")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == [
        {
            "upload_id": 11,
            "processing_job_id": 13,
            "description": "A bright room.",
            "attributes": {
                "is_real_estate": True,
                "room_type": "bedroom",
                "furniture": "bed, side table",
                "quality": "modern",
                "details": "wooden floor, white walls",
            },
        }
    ]


@pytest.mark.asyncio
async def test_list_real_estate_processing_results_returns_empty_and_not_found() -> None:
    class FakeService:
        async def list_processing_results(self, real_estate_id: int) -> list[dict] | None:
            return [] if real_estate_id == 7 else None

    app.dependency_overrides[get_real_estate_service] = lambda: FakeService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            empty = await client.get("/api/v1/real-estates/7/processing-results")
            missing = await client.get("/api/v1/real-estates/404/processing-results")
    finally:
        app.dependency_overrides.clear()

    assert empty.status_code == 200
    assert empty.json() == []
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Real estate not found"}


@pytest.mark.asyncio
async def test_add_real_estate_photo_returns_queued_processing_job() -> None:
    class FakeService:
        async def add_photo(self, real_estate_id: int, file) -> dict | None:
            assert real_estate_id == 7
            return {
                "upload": {
                    "id": 11,
                    "original_filename": "room.jpg",
                    "stored_filename": "stored-room.jpg",
                    "file_path": "/tmp/stored-room.jpg",
                    "content_type": "image/jpeg",
                    "size_bytes": 10,
                    "created_at": NOW,
                },
                "latest_processing_job": {
                    "id": 13,
                    "upload_id": 11,
                    "state": "queued",
                    "provider": "openrouter",
                    "model": "openai/gpt-4.1-mini",
                    "prompt": "Describe the image.",
                    "description": None,
                    "raw_response": None,
                    "error_message": None,
                    "created_at": NOW,
                    "updated_at": NOW,
                    "started_at": None,
                    "completed_at": None,
                    "attempt_count": 0,
                    "max_attempts": 3,
                    "next_attempt_at": NOW,
                },
            }

    app.dependency_overrides[get_real_estate_service] = lambda: FakeService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.post(
                "/api/v1/real-estates/7/photos",
                files={"file": ("room.jpg", b"image", "image/jpeg")},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["latest_processing_job"]["state"] == "queued"


@pytest.mark.asyncio
async def test_real_estate_endpoints_return_validation_and_not_found_errors() -> None:
    class FakeService:
        async def get(self, real_estate_id: int) -> None:
            return None

        async def add_photo(self, real_estate_id: int, file) -> None:
            return None

    app.dependency_overrides[get_real_estate_service] = lambda: FakeService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            missing = await client.get("/api/v1/real-estates/404")
            missing_photo_parent = await client.post(
                "/api/v1/real-estates/404/photos",
                files={"file": ("room.jpg", b"image", "image/jpeg")},
            )
            invalid_name = await client.post("/api/v1/real-estates", json={"name": "   "})
    finally:
        app.dependency_overrides.clear()

    assert missing.status_code == 404
    assert missing_photo_parent.status_code == 404
    assert invalid_name.status_code == 422


@pytest.mark.asyncio
async def test_add_real_estate_photo_maps_upload_errors() -> None:
    class FakeService:
        async def add_photo(self, real_estate_id: int, file) -> None:
            if file.content_type == "text/plain":
                raise UnsupportedRealEstatePhotoError
            raise ValueError("empty upload")

    app.dependency_overrides[get_real_estate_service] = lambda: FakeService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            unsupported = await client.post(
                "/api/v1/real-estates/7/photos",
                files={"file": ("notes.txt", b"notes", "text/plain")},
            )
            empty = await client.post(
                "/api/v1/real-estates/7/photos",
                files={"file": ("room.jpg", b"", "image/jpeg")},
            )
    finally:
        app.dependency_overrides.clear()

    assert unsupported.status_code == 415
    assert empty.status_code == 400
