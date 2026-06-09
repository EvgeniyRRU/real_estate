"""Upload repository abstractions and SQLAlchemy implementation."""

from abc import ABC, abstractmethod

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.real_estate import RealEstate
from app.models.upload import Upload


class AbstractUploadRepository(ABC):
    """Persistence boundary for upload records."""

    async def add(self, upload: Upload) -> Upload:
        """Persist and return an upload."""
        return await self._add(upload)

    async def get(self, upload_id: int) -> Upload | None:
        """Return an upload by id when it exists."""
        return await self._get(upload_id)

    @abstractmethod
    async def _add(self, upload: Upload) -> Upload:
        pass

    @abstractmethod
    async def _get(self, upload_id: int) -> Upload | None:
        pass


class SqlAlchemyUploadRepository(AbstractUploadRepository):
    """SQLAlchemy-backed upload repository."""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def _add(self, upload: Upload) -> Upload:
        self._db.add(upload)

        await self._db.commit()
        await self._db.refresh(upload)

        if upload.real_estate_id is not None:
            real_estate = await self._db.get(RealEstate, upload.real_estate_id)
            if real_estate is not None:
                self._db.expire(real_estate, ["photos"])

        return upload

    async def _get(self, upload_id: int) -> Upload | None:
        return await self._db.get(Upload, upload_id)
