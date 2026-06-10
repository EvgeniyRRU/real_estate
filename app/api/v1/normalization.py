from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.repositories.image_processing import SqlAlchemyImageProcessingJobRepository
from app.repositories.normalization import SqlAlchemyNormalizationJobRepository
from app.schemas.normalization import NormalizationJobRead
from app.services.normalization import NormalizationService
from app.services.normalization_dispatch import ArqNormalizationDispatcher

router = APIRouter(tags=["normalization"])
DatabaseDep = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
JobIdPath = Annotated[int, Path(ge=1)]


def get_normalization_service(db: DatabaseDep, settings: SettingsDep) -> NormalizationService:
    return NormalizationService(
        SqlAlchemyImageProcessingJobRepository(db),
        SqlAlchemyNormalizationJobRepository(db),
        settings,
        dispatcher=ArqNormalizationDispatcher(settings),
    )


NormalizationServiceDep = Annotated[NormalizationService, Depends(get_normalization_service)]


@router.get("/normalization-jobs/{job_id}", response_model=NormalizationJobRead)
async def read_normalization_job(job_id: JobIdPath, service: NormalizationServiceDep) -> NormalizationJobRead:
    job = await service.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Normalization job not found")
    return NormalizationJobRead.model_validate(job)
