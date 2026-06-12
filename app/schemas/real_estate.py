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


class RealEstateDetailRead(RealEstateSummaryRead):
    advertisement_generation_job_id: int | None = None
    advertisement_generation_state: str | None = None
    advertisement_description: str | None = None
    advertisement_generation_error: str | None = None
    photos: list[RealEstatePhotoRead]
