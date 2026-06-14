"""Real-estate repository abstractions and SQLAlchemy implementation."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.models.image_processing import ImageProcessingJob
from app.models.real_estate import RealEstate
from app.models.upload import Upload

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class AbstractRealEstateRepository(ABC):
    """Persistence boundary for real-estate objects."""

    async def add(self, real_estate: RealEstate) -> RealEstate:
        return await self._add(real_estate)

    async def get(self, real_estate_id: int) -> RealEstate | None:
        return await self._get(real_estate_id)

    async def list(self) -> list[RealEstate]:
        return await self._list()

    @abstractmethod
    async def _add(self, real_estate: RealEstate) -> RealEstate:
        pass

    @abstractmethod
    async def _get(self, real_estate_id: int) -> RealEstate | None:
        pass

    @abstractmethod
    async def _list(self) -> list[RealEstate]:
        pass


class SqlAlchemyRealEstateRepository(AbstractRealEstateRepository):
    """SQLAlchemy-backed real-estate repository."""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def _add(self, real_estate: RealEstate) -> RealEstate:
        self._db.add(real_estate)
        await self._db.commit()
        await self._db.refresh(real_estate, attribute_names=["photos"])
        return real_estate

    async def _get(self, real_estate_id: int) -> RealEstate | None:
        return await self._db.scalar(
            select(RealEstate)
            .where(RealEstate.id == real_estate_id)
            .execution_options(populate_existing=True)
            .options(
                selectinload(RealEstate.advertisement_generation_jobs),
                selectinload(RealEstate.photos)
                .selectinload(Upload.processing_jobs)
                .selectinload(ImageProcessingJob.normalization_job),
            )
        )

    async def _list(self) -> list[RealEstate]:
        real_estates = await self._db.scalars(
            select(RealEstate)
            .execution_options(populate_existing=True)
            .options(
                selectinload(RealEstate.advertisement_generation_jobs),
                selectinload(RealEstate.photos)
                .selectinload(Upload.processing_jobs)
                .selectinload(ImageProcessingJob.normalization_job),
            )
            .order_by(RealEstate.created_at.desc(), RealEstate.id.desc())
        )
        return list(real_estates)
