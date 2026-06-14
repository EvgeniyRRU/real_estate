import asyncio

from app.db.session import engine
from app.models import AuthSession, ImageProcessingJob, NormalizationJob, RealEstate, Upload, User
from app.models.base import Base

__all__ = ["AuthSession", "ImageProcessingJob", "NormalizationJob", "RealEstate", "Upload", "User"]


async def init_db() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


if __name__ == "__main__":
    asyncio.run(init_db())
