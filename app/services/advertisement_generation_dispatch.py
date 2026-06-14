from arq import create_pool
from arq.connections import RedisSettings

from app.core.config import Settings


def advertisement_generation_arq_job_id(job_id: int) -> str:
    return f"advertisement-generation:{job_id}"


class ArqAdvertisementGenerationDispatcher:
    def __init__(self, settings: Settings) -> None:
        self._redis_settings = RedisSettings.from_dsn(settings.redis_url)

    async def dispatch(self, job_id: int) -> None:
        redis = await create_pool(self._redis_settings)
        try:
            await redis.enqueue_job(
                "generate_advertisement", job_id, _job_id=advertisement_generation_arq_job_id(job_id)
            )
        finally:
            await redis.aclose()
