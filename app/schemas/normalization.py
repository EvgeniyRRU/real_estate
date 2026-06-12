from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator, model_validator


class RoomType(StrEnum):
    LIVING_ROOM = "living_room"
    KITCHEN = "kitchen"
    LIVING_ROOM_KITCHEN = "living_room_kitchen"
    BEDROOM = "bedroom"
    BATHROOM = "bathroom"
    TOILET = "toilet"
    COMBINED_BATHROOM = "combined_bathroom"
    HALLWAY = "hallway"
    CORRIDOR = "corridor"
    ENTRYWAY = "entryway"
    DINING_ROOM = "dining_room"
    OFFICE = "office"
    NURSERY = "nursery"
    DRESSING_ROOM = "dressing_room"
    PANTRY = "pantry"
    LAUNDRY_ROOM = "laundry_room"
    BALCONY = "balcony"
    LOGGIA = "loggia"
    UTILITY_ROOM = "utility_room"
    OTHER_ROOM = "other_room"


class Quality(StrEnum):
    UNFINISHED = "unfinished"
    NEEDS_RENOVATION = "needs_renovation"
    STANDARD = "standard"
    EURO = "euro"
    PREMIUM = "premium"


class ExtractedVLMAttributes(BaseModel):
    is_real_estate: bool = False
    room_type: str | None = None
    furniture: str | None = None
    quality: str | None = None
    details: str | None = None


class NormalizationInput(BaseModel):
    description: str
    attributes: ExtractedVLMAttributes


class NormalizedImageAttributes(BaseModel):
    is_real_estate: bool
    room_type: RoomType | None
    visible_features: list[str]
    quality: Quality | None
    style: str | None

    @model_validator(mode="before")
    @classmethod
    def default_legacy_is_real_estate(cls, data: Any) -> Any:
        if isinstance(data, dict) and "is_real_estate" not in data:
            return {"is_real_estate": False, **data}
        return data

    @field_validator("visible_features")
    @classmethod
    def normalize_visible_features(cls, features: list[str]) -> list[str]:
        normalized: list[str] = []
        for feature in features:
            normalized_feature = feature.strip()
            if not normalized_feature:
                error_message = "visible features must not be blank"
                raise ValueError(error_message)
            if normalized_feature not in normalized:
                normalized.append(normalized_feature)
        return normalized

    @field_validator("style")
    @classmethod
    def normalize_style(cls, style: str | None) -> str | None:
        if style is None:
            return None
        style = style.strip()
        return style or None


class NormalizationJobRead(BaseModel):
    id: int
    image_processing_job_id: int
    state: str
    provider: str
    model: str
    prompt: str
    attributes: NormalizedImageAttributes | None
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


class RealEstatePhotoProcessingResult(BaseModel):
    upload_id: int
    original_filename: str
    image_processing_job_id: int | None
    image_processing_state: str | None
    description: str | None
    normalization_job_id: int | None
    normalization_state: str | None
    normalization_error: str | None
    attributes: NormalizedImageAttributes | None
