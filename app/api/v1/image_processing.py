from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.repositories.image_processing import (
    AbstractImageProcessingJobRepository,
    SqlAlchemyImageProcessingJobRepository,
)
from app.repositories.uploads import AbstractUploadRepository, SqlAlchemyUploadRepository
from app.schemas.image_processing import ImageProcessingJobRead
from app.services.image_processing import ImageProcessingService
from app.services.image_processing_dispatch import ArqImageProcessingDispatcher

router = APIRouter(tags=["image-processing"])

DatabaseDep = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
UploadIdPath = Annotated[int, Path(ge=1)]
JobIdPath = Annotated[int, Path(ge=1)]


def get_upload_repository(db: DatabaseDep) -> AbstractUploadRepository:
    return SqlAlchemyUploadRepository(db)


def get_image_processing_job_repository(db: DatabaseDep) -> AbstractImageProcessingJobRepository:
    return SqlAlchemyImageProcessingJobRepository(db)


UploadRepositoryDep = Annotated[
    AbstractUploadRepository,
    Depends(get_upload_repository),
]
ImageProcessingJobRepositoryDep = Annotated[
    AbstractImageProcessingJobRepository,
    Depends(get_image_processing_job_repository),
]


def get_image_processing_service(
    uploads: UploadRepositoryDep,
    jobs: ImageProcessingJobRepositoryDep,
    settings: SettingsDep,
) -> ImageProcessingService:
    return ImageProcessingService(
        uploads_repo=uploads,
        jobs_repo=jobs,
        settings=settings,
        dispatcher=ArqImageProcessingDispatcher(settings),
    )


ImageProcessingServiceDep = Annotated[
    ImageProcessingService,
    Depends(get_image_processing_service),
]


@router.post(
    "/uploads/{upload_id}/processing-jobs",
    response_model=ImageProcessingJobRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_processing_job(
    upload_id: UploadIdPath,
    service: ImageProcessingServiceDep,
) -> ImageProcessingJobRead:
    job = await service.create_job(upload_id)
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
async def list_processing_jobs(
    upload_id: UploadIdPath,
    service: ImageProcessingServiceDep,
) -> list[ImageProcessingJobRead]:
    jobs = await service.list_jobs_for_upload(upload_id)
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
async def read_processing_job(
    job_id: JobIdPath,
    service: ImageProcessingServiceDep,
) -> ImageProcessingJobRead:
    job = await service.get_job(job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Processing job not found",
        )

    return ImageProcessingJobRead.model_validate(job)
