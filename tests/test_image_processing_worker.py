from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, cast

import pytest
from app.models.image_processing import ImageProcessingJob
from app.worker import (
    dispatch_advertisement_generation_job,
    dispatch_job,
    process_image,
    reconcile_advertisement_generation_jobs,
    reconcile_jobs,
)
from structlog.testing import capture_logs

if TYPE_CHECKING:
    from app.repositories.advertisement_generation import SqlAlchemyAdvertisementGenerationJobRepository
    from app.repositories.image_processing import AbstractImageProcessingJobRepository
    from app.services.advertisement_generation import AdvertisementGenerationService
    from arq.connections import ArqRedis


class FakeRedis:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int, str]] = []

    async def enqueue_job(self, function: str, job_id: int, _job_id: str) -> None:
        self.calls.append((function, job_id, _job_id))


@pytest.mark.asyncio
async def test_dispatch_job_uses_deterministic_arq_job_id() -> None:
    redis = FakeRedis()

    await dispatch_job(cast("ArqRedis", redis), 17)

    assert redis.calls == [("process_image", 17, "image-processing:17")]


@pytest.mark.asyncio
async def test_dispatch_advertisement_generation_job_uses_deterministic_arq_job_id() -> None:
    redis = FakeRedis()

    await dispatch_advertisement_generation_job(cast("ArqRedis", redis), 19)

    assert redis.calls == [("generate_advertisement", 19, "advertisement-generation:19")]


@pytest.mark.asyncio
async def test_process_image_uses_worker_service_factory() -> None:
    processed: list[int] = []

    class FakeService:
        async def process_job(self, job_id: int) -> None:
            processed.append(job_id)

    async def service_factory():
        yield FakeService()

    await process_image({"service_factory": service_factory}, 17)

    assert processed == [17]


@pytest.mark.asyncio
async def test_reconcile_resets_stale_jobs_and_dispatches_due_jobs() -> None:
    redis = FakeRedis()
    now = datetime.now(UTC)
    due = ImageProcessingJob(id=17)
    another_due = ImageProcessingJob(id=18)

    class FakeRepository:
        def __init__(self) -> None:
            self.cutoff: datetime | None = None

        async def reset_stale(self, cutoff: datetime, current_time: datetime) -> list[int]:
            self.cutoff = cutoff
            return [18]

        async def list_due(self, current_time: datetime) -> list[ImageProcessingJob]:
            return [due, another_due]

    repository = FakeRepository()

    with capture_logs() as logs:
        await reconcile_jobs(
            redis=cast("ArqRedis", redis),
            jobs_repo=cast("AbstractImageProcessingJobRepository", repository),
            stale_timeout=timedelta(minutes=10),
            now=now,
        )

    assert repository.cutoff == now - timedelta(minutes=10)
    assert redis.calls == [
        ("process_image", 17, "image-processing:17"),
        ("process_image", 18, "image-processing:18"),
    ]
    assert logs[-1] == {
        "event": "image_processing_reconciled",
        "reset_count": 1,
        "dispatched_count": 2,
        "log_level": "info",
    }


@pytest.mark.asyncio
async def test_reconcile_advertisement_generation_jobs_uses_idempotent_automatic_creation() -> None:
    redis = FakeRedis()
    now = datetime.now(UTC)
    created_ids: list[int] = []

    class FakeRepository:
        async def reset_stale(self, cutoff: datetime, current_time: datetime) -> None:
            pass

        async def list_candidate_real_estate_ids(self) -> list[int]:
            return [7]

        async def list_due(self, current_time: datetime) -> list:
            return []

    class FakeService:
        async def create_job(self, real_estate_id: int) -> None:
            created_ids.append(real_estate_id)

    await reconcile_advertisement_generation_jobs(
        redis=cast("ArqRedis", redis),
        jobs_repo=cast("SqlAlchemyAdvertisementGenerationJobRepository", FakeRepository()),
        service=cast("AdvertisementGenerationService", FakeService()),
        stale_timeout=timedelta(minutes=10),
        now=now,
    )

    assert created_ids == [7]
    assert redis.calls == []
