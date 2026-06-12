"""ARQ worker entrypoint for image processing."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from arq.connections import ArqRedis, RedisSettings

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import SessionLocal
from app.repositories.advertisement_generation import SqlAlchemyAdvertisementGenerationJobRepository
from app.repositories.image_processing import (
    AbstractImageProcessingJobRepository,
    SqlAlchemyImageProcessingJobRepository,
)
from app.repositories.normalization import AbstractNormalizationJobRepository, SqlAlchemyNormalizationJobRepository
from app.repositories.uploads import SqlAlchemyUploadRepository
from app.services.advertisement_generation import AdvertisementGenerationService
from app.services.advertisement_generation_dispatch import (
    ArqAdvertisementGenerationDispatcher,
    advertisement_generation_arq_job_id,
)
from app.services.image_processing import ImageProcessingService
from app.services.image_processing_dispatch import image_processing_arq_job_id
from app.services.normalization import NormalizationService
from app.services.normalization_dispatch import ArqNormalizationDispatcher, normalization_arq_job_id

settings = get_settings()
configure_logging(settings)
logger = structlog.get_logger(__name__)


async def dispatch_job(redis: ArqRedis, job_id: int) -> None:
    """Dispatch a database job with a deterministic ARQ id."""
    await redis.enqueue_job("process_image", job_id, _job_id=image_processing_arq_job_id(job_id))
    logger.info("image_processing_dispatched", job_id=job_id)


async def dispatch_normalization_job(redis: ArqRedis, job_id: int) -> None:
    await redis.enqueue_job("normalize_description", job_id, _job_id=normalization_arq_job_id(job_id))
    logger.info("normalization_dispatched", job_id=job_id)


async def dispatch_advertisement_generation_job(redis: ArqRedis, job_id: int) -> None:
    await redis.enqueue_job("generate_advertisement", job_id, _job_id=advertisement_generation_arq_job_id(job_id))
    logger.info("advertisement_generation_dispatched", job_id=job_id)


async def create_service() -> AsyncGenerator[ImageProcessingService]:
    """Yield an image processing service with a worker-owned database session."""
    async with SessionLocal() as db:
        image_jobs = SqlAlchemyImageProcessingJobRepository(db)
        normalization = NormalizationService(
            image_jobs_repo=image_jobs,
            jobs_repo=SqlAlchemyNormalizationJobRepository(db),
            settings=get_settings(),
            dispatcher=ArqNormalizationDispatcher(get_settings()),
        )
        yield ImageProcessingService(
            uploads_repo=SqlAlchemyUploadRepository(db),
            jobs_repo=image_jobs,
            settings=get_settings(),
            normalization_service=normalization,
        )


async def create_normalization_service() -> AsyncGenerator[NormalizationService]:
    async with SessionLocal() as db:
        advertisement = AdvertisementGenerationService(
            SqlAlchemyAdvertisementGenerationJobRepository(db),
            get_settings(),
            dispatcher=ArqAdvertisementGenerationDispatcher(get_settings()),
        )
        yield NormalizationService(
            image_jobs_repo=SqlAlchemyImageProcessingJobRepository(db),
            jobs_repo=SqlAlchemyNormalizationJobRepository(db),
            settings=get_settings(),
            advertisement_generation_service=advertisement,
        )


async def create_advertisement_generation_service() -> AsyncGenerator[AdvertisementGenerationService]:
    async with SessionLocal() as db:
        yield AdvertisementGenerationService(SqlAlchemyAdvertisementGenerationJobRepository(db), get_settings())


async def process_image(ctx: dict[str, Any], job_id: int) -> None:
    """Process one persisted image processing job."""
    service_factory = ctx.get("service_factory", create_service)
    async for service in service_factory():
        await service.process_job(job_id)


async def normalize_description(ctx: dict[str, Any], job_id: int) -> None:
    service_factory = ctx.get("normalization_service_factory", create_normalization_service)
    async for service in service_factory():
        await service.process_job(job_id)


async def generate_advertisement(ctx: dict[str, Any], job_id: int) -> None:
    service_factory = ctx.get("advertisement_generation_service_factory", create_advertisement_generation_service)
    async for service in service_factory():
        await service.process_job(job_id)


async def reconcile_jobs(
    redis: ArqRedis,
    jobs_repo: AbstractImageProcessingJobRepository,
    stale_timeout: timedelta,
    now: datetime | None = None,
) -> None:
    """Recover stale jobs and dispatch all due queued jobs."""
    current_time = now or datetime.now(UTC)
    reset_ids = await jobs_repo.reset_stale(current_time - stale_timeout, current_time)
    due_jobs = await jobs_repo.list_due(current_time)
    for job in due_jobs:
        await dispatch_job(redis, job.id)
    if reset_ids or due_jobs:
        logger.info(
            "image_processing_reconciled",
            reset_count=len(reset_ids),
            dispatched_count=len(due_jobs),
        )


async def reconcile_normalization_jobs(
    redis: ArqRedis,
    jobs_repo: AbstractNormalizationJobRepository,
    service: NormalizationService,
    stale_timeout: timedelta,
    now: datetime | None = None,
) -> None:
    current_time = now or datetime.now(UTC)
    await jobs_repo.reset_stale(current_time - stale_timeout, current_time)
    for image_job_id in await jobs_repo.list_successful_image_jobs_without_normalization():
        await service.create_job(image_job_id)
    for job in await jobs_repo.list_due(current_time):
        await dispatch_normalization_job(redis, job.id)


async def reconcile_advertisement_generation_jobs(
    redis: ArqRedis,
    jobs_repo: SqlAlchemyAdvertisementGenerationJobRepository,
    service: AdvertisementGenerationService,
    stale_timeout: timedelta,
    now: datetime | None = None,
) -> None:
    current_time = now or datetime.now(UTC)
    await jobs_repo.reset_stale(current_time - stale_timeout, current_time)
    for real_estate_id in await jobs_repo.list_candidate_real_estate_ids():
        await service.create_job(real_estate_id)
    for job in await jobs_repo.list_due(current_time):
        await dispatch_advertisement_generation_job(redis, job.id)


async def reconcile_loop(ctx: dict[str, Any]) -> None:
    """Periodically reconcile durable database jobs with Redis."""
    settings: Settings = ctx["settings"]
    while True:
        try:
            async with SessionLocal() as db:
                await reconcile_jobs(
                    redis=ctx["redis"],
                    jobs_repo=SqlAlchemyImageProcessingJobRepository(db),
                    stale_timeout=timedelta(seconds=settings.image_processing_stale_timeout_seconds),
                )
                normalization_repo = SqlAlchemyNormalizationJobRepository(db)
                await reconcile_normalization_jobs(
                    redis=ctx["redis"],
                    jobs_repo=normalization_repo,
                    service=NormalizationService(
                        image_jobs_repo=SqlAlchemyImageProcessingJobRepository(db),
                        jobs_repo=normalization_repo,
                        settings=settings,
                    ),
                    stale_timeout=timedelta(seconds=settings.normalization_stale_timeout_seconds),
                )
                advertisement_repo = SqlAlchemyAdvertisementGenerationJobRepository(db)
                await reconcile_advertisement_generation_jobs(
                    redis=ctx["redis"],
                    jobs_repo=advertisement_repo,
                    service=AdvertisementGenerationService(advertisement_repo, settings),
                    stale_timeout=timedelta(seconds=settings.advertisement_generation_stale_timeout_seconds),
                )
        except Exception as exc:
            logger.exception("image_processing_reconciliation_failed", error_type=type(exc).__name__)
        await asyncio.sleep(
            min(
                settings.image_processing_reconcile_interval_seconds,
                settings.normalization_reconcile_interval_seconds,
                settings.advertisement_generation_reconcile_interval_seconds,
            )
        )


async def startup(ctx: dict[str, Any]) -> None:
    """Start the background reconciliation loop."""
    ctx["settings"] = get_settings()
    ctx["reconcile_task"] = asyncio.create_task(reconcile_loop(ctx))
    logger.info("worker_started")


async def shutdown(ctx: dict[str, Any]) -> None:
    """Stop the background reconciliation loop."""
    task: asyncio.Task[None] = ctx["reconcile_task"]
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
    logger.info("worker_stopped")


class WorkerSettings:
    """ARQ worker configuration."""

    functions = [process_image, normalize_description, generate_advertisement]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    keep_result = 0
    max_tries = 1
