from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.upload import Upload


class UploadService:
    def __init__(self, db: Session, settings: Settings) -> None:
        self.db = db
        self.upload_dir = Path(settings.upload_dir)

    def save(self, file: UploadFile) -> Upload:
        original_filename = file.filename or "upload"
        suffix = Path(original_filename).suffix
        stored_filename = f"{uuid4().hex}{suffix}"
        file_path = self.upload_dir / stored_filename

        self.upload_dir.mkdir(parents=True, exist_ok=True)
        file.file.seek(0)
        data = file.file.read()
        if not data:
            raise ValueError("empty upload")

        file_path.write_bytes(data)

        upload = Upload(
            original_filename=original_filename,
            stored_filename=stored_filename,
            file_path=str(file_path),
            content_type=file.content_type or "application/octet-stream",
            size_bytes=len(data),
        )
        self.db.add(upload)
        self.db.commit()
        self.db.refresh(upload)
        return upload
