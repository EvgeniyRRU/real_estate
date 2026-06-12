from arq import create_pool
from arq.connections import RedisSettings

from app.core.config import Settings


def normalization_arq_job_id(job_id: int) -> str:
    return f"normalization:{job_id}"


class ArqNormalizationDispatcher:
    def __init__(self, settings: Settings) -> None:
        self._redis_settings = RedisSettings.from_dsn(settings.redis_url)

    async def dispatch(self, job_id: int) -> None:
        redis = await create_pool(self._redis_settings)
        try:
            await redis.enqueue_job("normalize_description", job_id, _job_id=normalization_arq_job_id(job_id))
        finally:
            await redis.aclose()
