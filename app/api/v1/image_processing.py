from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.schemas.image_processing import ImageProcessingJobRead
from app.services.image_processing import ImageProcessingService

router = APIRouter(tags=["image-processing"])

DatabaseDep = Annotated[Session, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
UploadIdPath = Annotated[int, Path(ge=1)]
JobIdPath = Annotated[int, Path(ge=1)]


def get_image_processing_service(
    db: DatabaseDep,
    settings: SettingsDep,
) -> ImageProcessingService:
    return ImageProcessingService(db=db, settings=settings)


ImageProcessingServiceDep = Annotated[
    ImageProcessingService,
    Depends(get_image_processing_service),
]


@router.post(
    "/uploads/{upload_id}/processing-jobs",
    response_model=ImageProcessingJobRead,
    status_code=status.HTTP_201_CREATED,
)
def create_processing_job(
    upload_id: UploadIdPath,
    service: ImageProcessingServiceDep,
) -> ImageProcessingJobRead:
    job = service.create_job(upload_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Upload not found",
        )

    return ImageProcessingJobRead.model_validate(job)


@router.get(
    "/uploads/{upload_id}/processing-jobs",
    response_model=list[ImageProcessingJobRead],
)
def list_processing_jobs(
    upload_id: UploadIdPath,
    service: ImageProcessingServiceDep,
) -> list[ImageProcessingJobRead]:
    jobs = service.list_jobs_for_upload(upload_id)
    if jobs is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Upload not found",
        )

    return [ImageProcessingJobRead.model_validate(job) for job in jobs]


@router.get(
    "/processing-jobs/{job_id}",
    response_model=ImageProcessingJobRead,
)
def read_processing_job(
    job_id: JobIdPath,
    service: ImageProcessingServiceDep,
) -> ImageProcessingJobRead:
    job = service.get_job(job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Processing job not found",
        )

    return ImageProcessingJobRead.model_validate(job)
