from datetime import UTC, datetime
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.v1.uploads import get_upload_repository, get_upload_service
from app.core.config import Settings, get_settings
from app.main import app
from app.models.upload import Upload


@pytest.mark.asyncio
async def test_upload_stores_image_and_returns_metadata(tmp_path: Path) -> None:
    class FakeService:
        async def save(self, file):
            return {
                "id": 1,
                "original_filename": "avatar.png",
                "stored_filename": "stored-avatar.png",
                "file_path": str(tmp_path / "stored-avatar.png"),
                "content_type": "image/png",
                "size_bytes": 8,
                "created_at": "2026-05-23T00:00:00Z",
            }

    app.dependency_overrides[get_upload_service] = lambda: FakeService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.post(
                "/api/v1/upload",
                files={"file": ("avatar.png", b"\x89PNGdata", "image/png")},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["original_filename"] == "avatar.png"
    assert response.json()["content_type"] == "image/png"
    assert response.json()["size_bytes"] == 8


@pytest.mark.asyncio
async def test_upload_rejects_non_image_file() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        response = await client.post(
            "/api/v1/upload",
            files={"file": ("notes.txt", b"hello", "text/plain")},
        )

    assert response.status_code == 415
    assert response.json() == {"detail": "Only image uploads are supported"}


@pytest.mark.asyncio
async def test_upload_endpoint_uses_repository_dependency(tmp_path: Path) -> None:
    class FakeUploadRepository:
        async def add(self, upload: Upload) -> Upload:
            upload.id = 7
            upload.created_at = datetime(2026, 5, 23, tzinfo=UTC)
            return upload

    app.dependency_overrides[get_upload_repository] = lambda: FakeUploadRepository()
    app.dependency_overrides[get_settings] = lambda: Settings(
        DATABASE_URL="postgresql+psycopg://postgres:postgres@localhost:5432/test",
        UPLOAD_DIR=str(tmp_path),
    )
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.post(
                "/api/v1/upload",
                files={"file": ("avatar.png", b"\x89PNGdata", "image/png")},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    body = response.json()
    assert Path(body["file_path"]).read_bytes() == b"\x89PNGdata"
    assert Path(body["file_path"]).parent == tmp_path
