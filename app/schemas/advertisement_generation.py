from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.schemas.normalization import Quality, RoomType


class AdvertisementPhotoAttributes(BaseModel):
    normalization_job_id: int
    room_type: RoomType | None
    visible_features: list[str]
    quality: Quality | None
    style: str | None


class AdvertisementGenerationInput(BaseModel):
    real_estate_name: str
    photos: list[AdvertisementPhotoAttributes]


class AdvertisementGenerationJobRead(BaseModel):
    id: int
    real_estate_id: int
    state: str
    normalization_job_ids: list[int]
    snapshot_hash: str
    run_number: int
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
