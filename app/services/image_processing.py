import base64
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.image_processing import ImageProcessingJob, ImageProcessingState
from app.models.upload import Upload


class InvalidImageProcessingTransitionError(ValueError):
    pass


class VLMClient(Protocol):
    def describe_image(self, image_path: Path, content_type: str) -> tuple[str, Any]:
        pass


class OpenRouterVLMClient:
    def __init__(self, settings: Settings, http_client: Any | None = None) -> None:
        self.settings = settings
        self.http_client = http_client or httpx.Client()

    def describe_image(self, image_path: Path, content_type: str) -> tuple[str, Any]:
        if not self.settings.openrouter_api_key:
            raise ValueError("OPENROUTER_API_KEY is required to process images")

        image_bytes = image_path.read_bytes()
        encoded_image = base64.b64encode(image_bytes).decode("ascii")
        data_url = f"data:{content_type};base64,{encoded_image}"
        response = self.http_client.post(
            f"{self.settings.openrouter_base_url.rstrip('/')}/chat/completions",
            headers={
                "Authorization": f"Bearer {self.settings.openrouter_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.settings.openrouter_vlm_model,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": self.settings.vlm_description_prompt,
                            },
                            {
                                "type": "image_url",
                                "image_url": {"url": data_url},
                            },
                        ],
                    },
                ],
            },
            timeout=60.0,
        )
        response.raise_for_status()
        raw_response = response.json()
        description = raw_response["choices"][0]["message"]["content"]
        if not isinstance(description, str) or not description:
            raise ValueError("OpenRouter response did not include a description")

        return description, raw_response


class ImageProcessingService:
    def __init__(
        self,
        db: Session,
        settings: Settings,
        vlm_client: VLMClient | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.vlm_client = vlm_client or OpenRouterVLMClient(settings=settings)

    def create_job(self, upload_id: int) -> ImageProcessingJob | None:
        upload = self.db.get(Upload, upload_id)
        if upload is None:
            return None

        now = datetime.now(timezone.utc)
        job = ImageProcessingJob(
            upload_id=upload.id,
            state=ImageProcessingState.QUEUED.value,
            provider="openrouter",
            model=self.settings.openrouter_vlm_model,
            prompt=self.settings.vlm_description_prompt,
            created_at=now,
            updated_at=now,
        )
        self.db.add(job)
        self.db.commit()
        self.db.refresh(job)
        return job

    def get_job(self, job_id: int) -> ImageProcessingJob | None:
        return self.db.get(ImageProcessingJob, job_id)

    def list_jobs_for_upload(self, upload_id: int) -> list[ImageProcessingJob] | None:
        upload = self.db.get(Upload, upload_id)
        if upload is None:
            return None

        return list(
            self.db.scalars(
                select(ImageProcessingJob)
                .where(ImageProcessingJob.upload_id == upload_id)
                .order_by(ImageProcessingJob.created_at.desc(), ImageProcessingJob.id.desc())
            )
        )

    def process_job(self, job_id: int) -> ImageProcessingJob | None:
        job = self.get_job(job_id)
        if job is None:
            return None

        self.mark_processing(job)
        try:
            description, raw_response = self.vlm_client.describe_image(
                image_path=Path(job.upload.file_path),
                content_type=job.upload.content_type,
            )
        except Exception as exc:
            self.mark_failed(job=job, error_message=str(exc))
            return job

        self.mark_succeeded(
            job=job,
            description=description,
            raw_response=raw_response,
        )
        return job

    def mark_processing(self, job: ImageProcessingJob) -> ImageProcessingJob:
        self._ensure_transition(job, ImageProcessingState.QUEUED)
        now = datetime.now(timezone.utc)
        job.state = ImageProcessingState.PROCESSING.value
        job.started_at = now
        job.updated_at = now
        self.db.commit()
        self.db.refresh(job)
        return job

    def mark_succeeded(
        self,
        job: ImageProcessingJob,
        description: str,
        raw_response: Any,
    ) -> ImageProcessingJob:
        self._ensure_transition(job, ImageProcessingState.PROCESSING)
        now = datetime.now(timezone.utc)
        job.state = ImageProcessingState.SUCCEEDED.value
        job.description = description
        job.raw_response = raw_response
        job.error_message = None
        job.completed_at = now
        job.updated_at = now
        self.db.commit()
        self.db.refresh(job)
        return job

    def mark_failed(
        self,
        job: ImageProcessingJob,
        error_message: str,
    ) -> ImageProcessingJob:
        self._ensure_transition(job, ImageProcessingState.PROCESSING)
        now = datetime.now(timezone.utc)
        job.state = ImageProcessingState.FAILED.value
        job.error_message = error_message
        job.completed_at = now
        job.updated_at = now
        self.db.commit()
        self.db.refresh(job)
        return job

    def _ensure_transition(
        self,
        job: ImageProcessingJob,
        expected_state: ImageProcessingState,
    ) -> None:
        if job.state != expected_state.value:
            raise InvalidImageProcessingTransitionError(
                f"Cannot transition image processing job {job.id} from {job.state}"
            )
