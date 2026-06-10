from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Path, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.repositories.image_processing import SqlAlchemyImageProcessingJobRepository
from app.repositories.real_estates import AbstractRealEstateRepository, SqlAlchemyRealEstateRepository
from app.repositories.uploads import SqlAlchemyUploadRepository
from app.schemas.normalization import RealEstatePhotoProcessingResult
from app.schemas.real_estate import (
    RealEstateCreate,
    RealEstateDetailRead,
    RealEstatePhotoRead,
    RealEstateSummaryRead,
)
from app.services.image_processing import ImageProcessingService
from app.services.image_processing_dispatch import ArqImageProcessingDispatcher
from app.services.real_estates import RealEstateService, UnsupportedRealEstatePhotoError
from app.services.uploads import UploadService

router = APIRouter(prefix="/real-estates", tags=["real-estates"])

DatabaseDep = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
RealEstateIdPath = Annotated[int, Path(ge=1)]
UploadFileDep = Annotated[UploadFile, File()]


def get_real_estate_repository(db: DatabaseDep) -> AbstractRealEstateRepository:
    return SqlAlchemyRealEstateRepository(db)


RealEstateRepositoryDep = Annotated[
    AbstractRealEstateRepository,
    Depends(get_real_estate_repository),
]


def get_real_estate_service(
    real_estates: RealEstateRepositoryDep,
    db: DatabaseDep,
    settings: SettingsDep,
) -> RealEstateService:
    uploads = SqlAlchemyUploadRepository(db)
    jobs = SqlAlchemyImageProcessingJobRepository(db)
    return RealEstateService(
        real_estates_repo=real_estates,
        upload_service=UploadService(uploads_repo=uploads, settings=settings),
        processing_service=ImageProcessingService(
            uploads_repo=uploads,
            jobs_repo=jobs,
            settings=settings,
            dispatcher=ArqImageProcessingDispatcher(settings),
        ),
    )


RealEstateServiceDep = Annotated[RealEstateService, Depends(get_real_estate_service)]


@router.post(
    "",
    response_model=RealEstateSummaryRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_real_estate(payload: RealEstateCreate, service: RealEstateServiceDep) -> RealEstateSummaryRead:
    return await service.create(payload.name)


@router.get("", response_model=list[RealEstateSummaryRead])
async def list_real_estates(service: RealEstateServiceDep) -> list[RealEstateSummaryRead]:
    return await service.list()


@router.get("/{real_estate_id}", response_model=RealEstateDetailRead)
async def read_real_estate(real_estate_id: RealEstateIdPath, service: RealEstateServiceDep) -> RealEstateDetailRead:
    real_estate = await service.get(real_estate_id)
    if real_estate is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Real estate not found")
    return real_estate


@router.get("/{real_estate_id}/processing-results", response_model=list[RealEstatePhotoProcessingResult])
async def read_real_estate_processing_results(
    real_estate_id: RealEstateIdPath,
    service: RealEstateServiceDep,
) -> list[RealEstatePhotoProcessingResult]:
    results = await service.get_processing_results(real_estate_id)
    if results is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Real estate not found")
    return results


@router.post(
    "/{real_estate_id}/photos",
    response_model=RealEstatePhotoRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_real_estate_photo(
    real_estate_id: RealEstateIdPath,
    file: UploadFileDep,
    service: RealEstateServiceDep,
) -> RealEstatePhotoRead:
    try:
        photo = await service.add_photo(real_estate_id, file)
    except UnsupportedRealEstatePhotoError as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only image uploads are supported",
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty",
        ) from exc

    if photo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Real estate not found")
    return photo
