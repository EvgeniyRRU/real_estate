import asyncio

from app.db.session import engine
from app.models import ImageProcessingJob, NormalizationJob, RealEstate, Upload
from app.models.base import Base

__all__ = ["ImageProcessingJob", "NormalizationJob", "RealEstate", "Upload"]


async def init_db() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


if __name__ == "__main__":
    asyncio.run(init_db())
