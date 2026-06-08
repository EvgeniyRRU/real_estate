from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import pytest
from structlog.testing import capture_logs
from fastapi import UploadFile
from starlette.datastructures import Headers

from app.core.config import Settings
from app.models.upload import Upload
from app.repositories.uploads import AbstractUploadRepository
from app.services.uploads import UploadService


class FailingUploadRepository(AbstractUploadRepository):
    async def _add(self, upload: Upload) -> Upload:
        pytest.fail("unexpected upload repository add")

    async def _get(self, upload_id: int) -> Upload | None:
        pytest.fail("unexpected upload repository get")


@pytest.mark.asyncio
async def test_upload_service_writes_image_to_configured_upload_dir(tmp_path: Path) -> None:
    class FakeUploadRepository(FailingUploadRepository):
        async def add(self, upload: Upload) -> Upload:
            self.upload = upload
            upload.id = 7
            upload.created_at = datetime(2026, 5, 23, tzinfo=UTC)
            return upload

    repository = FakeUploadRepository()
    service = UploadService(
        uploads_repo=repository,
        settings=Settings(
            DATABASE_URL="postgresql+psycopg://postgres:postgres@localhost:5432/test",
            UPLOAD_DIR=str(tmp_path),
        ),
    )
    file = UploadFile(
        file=BytesIO(b"\x89PNGdata"),
        filename="avatar.png",
        headers=Headers({"content-type": "image/png"}),
    )

    with capture_logs() as logs:
        upload = await service.save(file)

    assert upload.id == 7
    assert repository.upload.original_filename == "avatar.png"
    assert repository.upload.content_type == "image/png"
    assert Path(upload.file_path).read_bytes() == b"\x89PNGdata"
    assert Path(upload.file_path).parent == tmp_path
    assert logs == [
        {
            "event": "upload_stored",
            "upload_id": 7,
            "content_type": "image/png",
            "size_bytes": 8,
            "log_level": "info",
        }
    ]


@pytest.mark.asyncio
async def test_upload_service_uses_unique_stored_names_for_same_original_filename(
    tmp_path: Path,
) -> None:
    class FakeUploadRepository(FailingUploadRepository):
        async def add(self, upload: Upload) -> Upload:
            return upload

    service = UploadService(
        uploads_repo=FakeUploadRepository(),
        settings=Settings(
            DATABASE_URL="postgresql+psycopg://postgres:postgres@localhost:5432/test",
            UPLOAD_DIR=str(tmp_path),
        ),
    )
    first = UploadFile(
        file=BytesIO(b"first image"),
        filename="photo.jpg",
        headers=Headers({"content-type": "image/jpeg"}),
    )
    second = UploadFile(
        file=BytesIO(b"second image"),
        filename="photo.jpg",
        headers=Headers({"content-type": "image/jpeg"}),
    )

    first_upload = await service.save(first)
    second_upload = await service.save(second)

    assert first_upload.original_filename == second_upload.original_filename == "photo.jpg"
    assert first_upload.stored_filename != second_upload.stored_filename
    assert first_upload.file_path != second_upload.file_path
    assert Path(first_upload.file_path).read_bytes() == b"first image"
    assert Path(second_upload.file_path).read_bytes() == b"second image"


@pytest.mark.asyncio
async def test_upload_service_rejects_empty_file(tmp_path: Path) -> None:
    class FakeUploadRepository(FailingUploadRepository):
        async def add(self, upload: Upload) -> Upload:
            pytest.fail("empty uploads should not be persisted")

    service = UploadService(
        uploads_repo=FakeUploadRepository(),
        settings=Settings(
            DATABASE_URL="postgresql+psycopg://postgres:postgres@localhost:5432/test",
            UPLOAD_DIR=str(tmp_path),
        ),
    )
    file = UploadFile(
        file=BytesIO(b""),
        filename="empty.png",
        headers=Headers({"content-type": "image/png"}),
    )

    with pytest.raises(ValueError, match="empty upload"):
        await service.save(file)


@pytest.mark.asyncio
async def test_upload_service_assigns_real_estate_owner(tmp_path: Path) -> None:
    class FakeUploadRepository(FailingUploadRepository):
        async def add(self, upload: Upload) -> Upload:
            return upload

    service = UploadService(
        uploads_repo=FakeUploadRepository(),
        settings=Settings(
            DATABASE_URL="postgresql+psycopg://postgres:postgres@localhost:5432/test",
            UPLOAD_DIR=str(tmp_path),
        ),
    )
    file = UploadFile(
        file=BytesIO(b"image"),
        filename="photo.jpg",
        headers=Headers({"content-type": "image/jpeg"}),
    )

    upload = await service.save(file, real_estate_id=7)

    assert upload.real_estate_id == 7
