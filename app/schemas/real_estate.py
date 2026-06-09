from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, StringConstraints

from app.models.real_estate import RealEstateStatus
from app.schemas.image_processing import ImageProcessingJobRead
from app.schemas.upload import UploadRead

RealEstateName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class RealEstateCreate(BaseModel):
    name: RealEstateName


class RealEstateSummaryRead(BaseModel):
    id: int
    name: str
    status: RealEstateStatus
    photo_count: int
    processing_count: int
    succeeded_count: int
    failed_count: int
    created_at: datetime
    updated_at: datetime


class RealEstatePhotoRead(BaseModel):
    upload: UploadRead
    latest_processing_job: ImageProcessingJobRead | None


class RealEstateDescriptionAttributes(BaseModel):
    is_real_estate: bool | None = None
    room_type: str | None = None
    furniture: str | None = None
    quality: str | None = None
    details: str | None = None


class RealEstateProcessingResultRead(BaseModel):
    upload_id: int
    processing_job_id: int
    description: str
    attributes: RealEstateDescriptionAttributes


class RealEstateDetailRead(RealEstateSummaryRead):
    photos: list[RealEstatePhotoRead]
