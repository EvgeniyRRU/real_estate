from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class ImageProcessingJobRead(BaseModel):
    id: int
    upload_id: int
    state: str
    provider: str
    model: str
    prompt: str
    description: str | None
    raw_response: Any | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    attempt_count: int
    max_attempts: int
    next_attempt_at: datetime

    model_config = ConfigDict(from_attributes=True)
