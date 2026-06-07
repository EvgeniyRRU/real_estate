"""ARQ transport for image processing jobs."""

from arq import create_pool
from arq.connections import RedisSettings

from app.core.config import Settings


def image_processing_arq_job_id(job_id: int) -> str:
    """Return the deterministic ARQ id for a database job."""
    return f"image-processing:{job_id}"


class ArqImageProcessingDispatcher:
    """Dispatch persisted image processing jobs to Redis through ARQ."""

    def __init__(self, settings: Settings) -> None:
        self._redis_settings = RedisSettings.from_dsn(settings.redis_url)

    async def dispatch(self, job_id: int) -> None:
        redis = await create_pool(self._redis_settings)
        try:
            await redis.enqueue_job(
                "process_image",
                job_id,
                _job_id=image_processing_arq_job_id(job_id),
            )
        finally:
            await redis.aclose()
