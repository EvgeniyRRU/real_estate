from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.repositories.advertisement_generation import SqlAlchemyAdvertisementGenerationJobRepository
from app.schemas.advertisement_generation import AdvertisementGenerationJobRead
from app.services.advertisement_generation import AdvertisementGenerationService
from app.services.advertisement_generation_dispatch import ArqAdvertisementGenerationDispatcher

router = APIRouter(tags=["advertisement-generation"])
DatabaseDep = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
JobIdPath = Annotated[int, Path(ge=1)]


def get_advertisement_generation_service(db: DatabaseDep, settings: SettingsDep) -> AdvertisementGenerationService:
    return AdvertisementGenerationService(
        SqlAlchemyAdvertisementGenerationJobRepository(db),
        settings,
        dispatcher=ArqAdvertisementGenerationDispatcher(settings),
    )


AdvertisementGenerationServiceDep = Annotated[
    AdvertisementGenerationService,
    Depends(get_advertisement_generation_service),
]


@router.get("/advertisement-generation-jobs/{job_id}", response_model=AdvertisementGenerationJobRead)
async def read_advertisement_generation_job(
    job_id: JobIdPath,
    service: AdvertisementGenerationServiceDep,
) -> AdvertisementGenerationJobRead:
    job = await service.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Advertisement generation job not found")
    return AdvertisementGenerationJobRead.model_validate(job)
