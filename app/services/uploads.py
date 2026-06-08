"""Upload persistence and filesystem storage helpers."""

from pathlib import Path
from uuid import uuid4

import anyio
import structlog
from fastapi import UploadFile

from app.core.config import Settings
from app.models.upload import Upload
from app.repositories.uploads import AbstractUploadRepository

logger = structlog.get_logger(__name__)


class UploadService:
    """
    Service for storing uploaded files and recording upload metadata.

    The service coordinates two parts of the upload workflow: writing the
    incoming file bytes to the configured upload directory and creating the
    matching ``Upload`` database row. Route handlers should delegate upload
    business logic here so API modules can stay focused on request and response
    handling.

    Attributes:
        uploads_repo (AbstractUploadRepository): Persistence boundary used to store
            upload metadata records.
        upload_dir (Path): Directory where uploaded file bytes are stored.

    """

    def __init__(self, uploads_repo: AbstractUploadRepository, settings: Settings) -> None:
        """
        Initialize the upload service.

        Args:
            uploads_repo (AbstractUploadRepository): Repository used for persisting
                ``Upload`` model instances.
            settings (Settings): Application settings containing the configured
                upload directory path.

        """
        self._uploads_repo = uploads_repo
        self._upload_dir = Path(settings.upload_dir)

    async def save(self, file: UploadFile, real_estate_id: int | None = None) -> Upload:
        """
        Store an uploaded file and persist its metadata.

        The uploaded file is read from the beginning, written to the configured
        upload directory with a generated UUID-based filename, and represented
        by a committed ``Upload`` database record. The original filename is kept
        for metadata purposes, while the stored filename is generated to avoid
        collisions between uploads that share the same client-provided name.

        Args:
            file (UploadFile): FastAPI upload object containing the file stream,
                optional client-provided filename, and optional content type.
            real_estate_id (int | None): Optional owner assigned to the upload.

        Returns:
            Upload: The committed and refreshed SQLAlchemy ``Upload`` instance
            containing the original filename, generated stored filename, saved
            filesystem path, content type, and byte size.

        Raises:
            ValueError: If the uploaded file stream is empty after rewinding and
                reading it from the beginning.
            OSError: If the upload directory cannot be created or the file bytes
                cannot be written to disk.
            SQLAlchemyError: If the database transaction fails while adding,
                committing, or refreshing the upload metadata record.

        """
        original_filename = file.filename or "upload"
        suffix = Path(original_filename).suffix
        stored_filename = f"{uuid4().hex}{suffix}"
        file_path = self._upload_dir / stored_filename

        await anyio.Path(self._upload_dir).mkdir(parents=True, exist_ok=True)
        await file.seek(0)
        data = await file.read()
        if not data:
            error_message = "empty upload"
            raise ValueError(error_message)

        await anyio.Path(file_path).write_bytes(data)

        upload = Upload(
            original_filename=original_filename,
            stored_filename=stored_filename,
            file_path=str(file_path),
            content_type=file.content_type or "application/octet-stream",
            size_bytes=len(data),
            real_estate_id=real_estate_id,
        )
        upload = await self._uploads_repo.add(upload)
        logger.info(
            "upload_stored",
            upload_id=upload.id,
            content_type=upload.content_type,
            size_bytes=upload.size_bytes,
        )
        return upload
