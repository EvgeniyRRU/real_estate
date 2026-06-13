from datetime import UTC, datetime

import pytest
from structlog.testing import capture_logs

from app.core.config import Settings
from app.models.advertisement_generation import AdvertisementGenerationJob, AdvertisementGenerationState
from app.models.normalization import NormalizationJob, NormalizationState
from app.models.real_estate import RealEstate
from app.schemas.advertisement_generation import AdvertisementGenerationInput
from app.services.advertisement_llm import JSONObject
from app.services.advertisement_generation import AdvertisementGenerationService, AdvertisementGenerationUnavailableError
from app.services.vlm import TransientVLMError


NOW = datetime(2026, 6, 12, tzinfo=UTC)


def normalization(job_id: int, *, is_real_estate: bool) -> NormalizationJob:
    return NormalizationJob(
        id=job_id,
        image_processing_job_id=job_id,
        state=NormalizationState.SUCCEEDED.value,
        provider="openrouter",
        model="model",
        prompt="prompt",
        attributes={
            "is_real_estate": is_real_estate,
            "room_type": "living_room" if is_real_estate else None,
            "visible_features": ["диван"] if is_real_estate else [],
            "quality": "standard" if is_real_estate else None,
            "style": "modern" if is_real_estate else None,
        },
        created_at=NOW,
        updated_at=NOW,
        next_attempt_at=NOW,
    )


@pytest.mark.asyncio
async def test_service_skips_and_logs_when_all_photos_are_not_real_estate() -> None:
    class FakeJobs:
        async def get_ready_snapshot(self, real_estate_id: int):
            assert real_estate_id == 7
            return [normalization(4, is_real_estate=False), normalization(5, is_real_estate=False)]

        async def get_for_snapshot(self, real_estate_id: int, snapshot_hash: str):
            return None

    service = AdvertisementGenerationService(FakeJobs(), Settings())

    with capture_logs() as logs:
        job = await service.create_job(7)

    assert job is None
    assert logs[-1]["event"] == "advertisement_generation_skipped"
    assert logs[-1]["reason"] == "no_real_estate_photos"
    assert logs[-1]["excluded_normalization_job_ids"] == [4, 5]


@pytest.mark.asyncio
async def test_service_automatic_creation_returns_existing_run_one() -> None:
    existing = AdvertisementGenerationJob(id=8, run_number=1)

    class FakeJobs:
        async def get_ready_snapshot(self, real_estate_id: int):
            return [normalization(5, is_real_estate=True)]

        async def get_for_snapshot(self, real_estate_id: int, snapshot_hash: str):
            return existing

        async def add(self, job: AdvertisementGenerationJob):
            raise AssertionError

    service = AdvertisementGenerationService(FakeJobs(), Settings())

    job = await service.create_job(7)

    assert job is existing


@pytest.mark.asyncio
async def test_service_processes_only_real_estate_photo_snapshot() -> None:
    non_real_estate = normalization(4, is_real_estate=False)
    real_estate = normalization(5, is_real_estate=True)

    class FakeJobs:
        def __init__(self) -> None:
            self.job: AdvertisementGenerationJob | None = None

        async def get_ready_snapshot(self, real_estate_id: int):
            return [non_real_estate, real_estate]

        async def get_for_snapshot(self, real_estate_id: int, snapshot_hash: str):
            return None

        async def add(self, job: AdvertisementGenerationJob):
            job.id = 8
            job.real_estate = RealEstate(id=7, name="Apartment", created_at=NOW, updated_at=NOW)
            self.job = job
            return job

        async def claim_due(self, job_id: int, now: datetime):
            assert self.job is not None
            self.job.state = AdvertisementGenerationState.PROCESSING.value
            self.job.attempt_count += 1
            return self.job

        async def get_normalizations(self, job_ids: list[int]):
            assert job_ids == [5]
            return [real_estate]

        async def save(self, job: AdvertisementGenerationJob):
            self.job = job
            return job

    class FakeClient:
        async def generate(self, generation_input: AdvertisementGenerationInput) -> tuple[str, JSONObject]:
            assert [photo.normalization_job_id for photo in generation_input.photos] == [5]
            return "Final ad", {"audit": True}

    jobs = FakeJobs()
    service = AdvertisementGenerationService(jobs, Settings(), client=FakeClient())
    job = await service.create_job(7)
    assert job is not None

    processed = await service.process_job(job.id)

    assert processed is not None
    assert processed.state == AdvertisementGenerationState.SUCCEEDED.value
    assert processed.normalization_job_ids == [5]
    assert processed.run_number == 1
    assert processed.description == "Final ad"


@pytest.mark.asyncio
async def test_service_manually_creates_next_run_from_latest_ready_snapshot() -> None:
    real_estate_photo = normalization(5, is_real_estate=True)

    class FakeJobs:
        def __init__(self) -> None:
            self.locked = False

        async def lock_real_estate(self, real_estate_id: int) -> bool:
            assert real_estate_id == 7
            self.locked = True
            return True

        async def get_ready_snapshot(self, real_estate_id: int, *, lock_uploads: bool = False):
            assert self.locked is True
            assert lock_uploads is True
            return [real_estate_photo]

        async def add_next_run(self, job: AdvertisementGenerationJob):
            assert job.run_number == 1
            job.id = 9
            job.run_number = 3
            return job

    class FakeDispatcher:
        def __init__(self) -> None:
            self.job_ids: list[int] = []

        async def dispatch(self, job_id: int) -> None:
            self.job_ids.append(job_id)

    dispatcher = FakeDispatcher()
    service = AdvertisementGenerationService(FakeJobs(), Settings(), dispatcher=dispatcher)

    job = await service.create_manual_job(7)

    assert job is not None
    assert job.id == 9
    assert job.run_number == 3
    assert job.normalization_job_ids == [5]
    assert dispatcher.job_ids == [9]


@pytest.mark.asyncio
async def test_service_manual_creation_returns_none_for_missing_real_estate() -> None:
    class FakeJobs:
        async def lock_real_estate(self, real_estate_id: int) -> bool:
            return False

    service = AdvertisementGenerationService(FakeJobs(), Settings())

    assert await service.create_manual_job(404) is None


@pytest.mark.asyncio
async def test_service_manual_creation_rejects_unavailable_snapshot() -> None:
    class FakeJobs:
        async def lock_real_estate(self, real_estate_id: int) -> bool:
            return True

        async def get_ready_snapshot(self, real_estate_id: int, *, lock_uploads: bool = False):
            assert lock_uploads is True
            return None

    service = AdvertisementGenerationService(FakeJobs(), Settings())

    with pytest.raises(AdvertisementGenerationUnavailableError):
        await service.create_manual_job(7)


@pytest.mark.asyncio
async def test_service_manual_creation_rejects_snapshot_without_real_estate_photos() -> None:
    class FakeJobs:
        async def lock_real_estate(self, real_estate_id: int) -> bool:
            return True

        async def get_ready_snapshot(self, real_estate_id: int, *, lock_uploads: bool = False):
            assert lock_uploads is True
            return [normalization(5, is_real_estate=False)]

    service = AdvertisementGenerationService(FakeJobs(), Settings())

    with pytest.raises(AdvertisementGenerationUnavailableError, match="no real-estate photos"):
        await service.create_manual_job(7)


@pytest.mark.asyncio
async def test_service_manual_creation_keeps_job_queued_when_dispatch_fails() -> None:
    real_estate_photo = normalization(5, is_real_estate=True)

    class FakeJobs:
        async def lock_real_estate(self, real_estate_id: int) -> bool:
            return True

        async def get_ready_snapshot(self, real_estate_id: int, *, lock_uploads: bool = False):
            assert lock_uploads is True
            return [real_estate_photo]

        async def add_next_run(self, job: AdvertisementGenerationJob):
            job.id = 9
            return job

    class FailingDispatcher:
        async def dispatch(self, job_id: int) -> None:
            raise RuntimeError

    service = AdvertisementGenerationService(FakeJobs(), Settings(), dispatcher=FailingDispatcher())

    job = await service.create_manual_job(7)

    assert job is not None
    assert job.state == AdvertisementGenerationState.QUEUED.value


@pytest.mark.asyncio
async def test_service_schedules_retry_after_transient_generation_failure() -> None:
    job = AdvertisementGenerationJob(
        id=8,
        real_estate_id=7,
        state=AdvertisementGenerationState.PROCESSING.value,
        normalization_job_ids=[5],
        snapshot_hash="snapshot",
        provider="openrouter",
        model="model",
        prompt="prompt",
        attempt_count=1,
        max_attempts=3,
        next_attempt_at=NOW,
        created_at=NOW,
        updated_at=NOW,
    )
    job.real_estate = RealEstate(id=7, name="Apartment", created_at=NOW, updated_at=NOW)

    class FakeJobs:
        async def claim_due(self, job_id: int, now: datetime):
            return job

        async def get_normalizations(self, job_ids: list[int]):
            return [normalization(5, is_real_estate=True)]

        async def save(self, saved_job: AdvertisementGenerationJob):
            return saved_job

    class FakeClient:
        async def generate(self, generation_input: AdvertisementGenerationInput) -> tuple[str, JSONObject]:
            raise TransientVLMError("temporary failure")

    service = AdvertisementGenerationService(FakeJobs(), Settings(), client=FakeClient())

    processed = await service.process_job(job.id)

    assert processed is not None
    assert processed.state == AdvertisementGenerationState.QUEUED.value
    assert processed.error_message == "temporary failure"
    assert processed.next_attempt_at > processed.updated_at
