from datetime import datetime

from pydantic import BaseModel, ConfigDict


class UploadRead(BaseModel):
    id: int
    original_filename: str
    stored_filename: str
    file_path: str
    content_type: str
    size_bytes: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
