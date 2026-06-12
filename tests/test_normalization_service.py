from datetime import UTC, datetime

import pytest

from app.core.config import Settings
from app.models.image_processing import ImageProcessingJob, ImageProcessingState
from app.models.normalization import NormalizationJob, NormalizationState
from app.schemas.normalization import NormalizationInput, NormalizedImageAttributes, Quality, RoomType
from app.services.llm_normalizer import JSONObject
from app.services.normalization import NormalizationService


class FakeImageJobs:
    def __init__(self, image_job: ImageProcessingJob) -> None:
        self.image_job = image_job

    async def get(self, job_id: int) -> ImageProcessingJob | None:
        return self.image_job if job_id == self.image_job.id else None


class FakeNormalizationJobs:
    def __init__(self) -> None:
        self.job: NormalizationJob | None = None

    async def get_for_image_processing_job(self, image_job_id: int) -> NormalizationJob | None:
        return self.job if self.job and self.job.image_processing_job_id == image_job_id else None

    async def add(self, job: NormalizationJob) -> NormalizationJob:
        job.id = 9
        self.job = job
        return job

    async def claim_due(self, job_id: int, now: datetime) -> NormalizationJob | None:
        if self.job is None or self.job.id != job_id:
            return None
        self.job.state = NormalizationState.PROCESSING.value
        self.job.attempt_count += 1
        return self.job

    async def save(self, job: NormalizationJob) -> NormalizationJob:
        self.job = job
        return job


@pytest.mark.asyncio
async def test_normalization_service_creates_one_job_for_successful_image_job() -> None:
    image_job = ImageProcessingJob(
        id=7,
        upload_id=2,
        state=ImageProcessingState.SUCCEEDED.value,
        provider="openrouter",
        model="vlm",
        prompt="Describe.",
        description="A modern living room.",
    )
    jobs = FakeNormalizationJobs()
    service = NormalizationService(FakeImageJobs(image_job), jobs, Settings())

    first = await service.create_job(image_job.id)
    second = await service.create_job(image_job.id)

    assert first is second
    assert first is not None
    assert first.state == NormalizationState.QUEUED.value
    assert first.model == service.settings.openrouter_llm_model


@pytest.mark.asyncio
async def test_normalization_service_processes_description_and_saves_attributes() -> None:
    attributes = NormalizedImageAttributes(
        is_real_estate=True,
        room_type=RoomType.LIVING_ROOM,
        visible_features=["диван"],
        quality=Quality.STANDARD,
        style="modern",
    )

    class FakeClient:
        async def normalize(
            self,
            normalization_input: NormalizationInput,
        ) -> tuple[NormalizedImageAttributes, JSONObject]:
            assert normalization_input.description == "A modern living room."
            assert normalization_input.attributes.is_real_estate is False
            assert normalization_input.attributes.room_type is None
            raw_response: JSONObject = {"provider": "response"}
            return attributes, raw_response

    image_job = ImageProcessingJob(
        id=7,
        upload_id=2,
        state=ImageProcessingState.SUCCEEDED.value,
        provider="openrouter",
        model="vlm",
        prompt="Describe.",
        description="A modern living room.",
        completed_at=datetime.now(UTC),
    )
    jobs = FakeNormalizationJobs()
    service = NormalizationService(FakeImageJobs(image_job), jobs, Settings(), normalizer_client=FakeClient())
    job = await service.create_job(image_job.id)
    assert job is not None
    job.image_processing_job = image_job

    processed = await service.process_job(job.id)

    assert processed is not None
    assert processed.state == NormalizationState.SUCCEEDED.value
    assert processed.attributes == attributes.model_dump(mode="json")
    assert processed.raw_response == {"provider": "response"}
