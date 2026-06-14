from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, PrivateAttr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO",
        alias="LOG_LEVEL",
    )
    log_format: Literal["console", "json"] = Field(default="console", alias="LOG_FORMAT")
    service_name: str = Field(default="diplome", alias="SERVICE_NAME")
    environment: str = Field(default="development", alias="ENVIRONMENT")
    database_url: str = Field(
        default="postgresql+psycopg://postgres:postgres@localhost:5432/diplome",
        alias="DATABASE_URL",
    )
    upload_dir: str = Field(default="uploads", alias="UPLOAD_DIR")
    openrouter_api_key: str | None = Field(default=None, alias="OPENROUTER_API_KEY")
    openrouter_base_url: str = Field(
        default="https://openrouter.ai/api/v1",
        alias="OPENROUTER_BASE_URL",
    )
    openrouter_vlm_model: str = Field(
        default="openai/gpt-4.1-mini",
        alias="OPENROUTER_VLM_MODEL",
    )
    openrouter_llm_model: str = Field(
        default="openai/gpt-4.1-mini",
        alias="OPENROUTER_LLM_MODEL",
    )
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")
    image_processing_max_attempts: int = Field(default=3, ge=1, alias="IMAGE_PROCESSING_MAX_ATTEMPTS")
    image_processing_retry_initial_delay_seconds: int = Field(
        default=10,
        ge=1,
        alias="IMAGE_PROCESSING_RETRY_INITIAL_DELAY_SECONDS",
    )
    image_processing_retry_max_delay_seconds: int = Field(
        default=30,
        ge=1,
        alias="IMAGE_PROCESSING_RETRY_MAX_DELAY_SECONDS",
    )
    image_processing_reconcile_interval_seconds: int = Field(
        default=5,
        ge=1,
        alias="IMAGE_PROCESSING_RECONCILE_INTERVAL_SECONDS",
    )
    image_processing_stale_timeout_seconds: int = Field(
        default=600,
        ge=1,
        alias="IMAGE_PROCESSING_STALE_TIMEOUT_SECONDS",
    )
    normalization_max_attempts: int = Field(default=3, ge=1, alias="NORMALIZATION_MAX_ATTEMPTS")
    normalization_retry_initial_delay_seconds: int = Field(
        default=10, ge=1, alias="NORMALIZATION_RETRY_INITIAL_DELAY_SECONDS"
    )
    normalization_retry_max_delay_seconds: int = Field(default=30, ge=1, alias="NORMALIZATION_RETRY_MAX_DELAY_SECONDS")
    normalization_reconcile_interval_seconds: int = Field(
        default=5, ge=1, alias="NORMALIZATION_RECONCILE_INTERVAL_SECONDS"
    )
    normalization_stale_timeout_seconds: int = Field(default=600, ge=1, alias="NORMALIZATION_STALE_TIMEOUT_SECONDS")
    advertisement_generation_max_attempts: int = Field(default=3, ge=1, alias="ADVERTISEMENT_GENERATION_MAX_ATTEMPTS")
    advertisement_generation_retry_initial_delay_seconds: int = Field(
        default=10, ge=1, alias="ADVERTISEMENT_GENERATION_RETRY_INITIAL_DELAY_SECONDS"
    )
    advertisement_generation_retry_max_delay_seconds: int = Field(
        default=30, ge=1, alias="ADVERTISEMENT_GENERATION_RETRY_MAX_DELAY_SECONDS"
    )
    advertisement_generation_reconcile_interval_seconds: int = Field(
        default=5, ge=1, alias="ADVERTISEMENT_GENERATION_RECONCILE_INTERVAL_SECONDS"
    )
    advertisement_generation_stale_timeout_seconds: int = Field(
        default=600, ge=1, alias="ADVERTISEMENT_GENERATION_STALE_TIMEOUT_SECONDS"
    )
    vlm_description_prompt_path: Path = Field(
        default=Path("prompts/vlm_description.md"),
        alias="VLM_DESCRIPTION_PROMPT_PATH",
    )
    llm_normalization_prompt_path: Path = Field(
        default=Path(__file__).resolve().parents[2] / "prompts/llm_normalization.md",
        alias="LLM_NORMALIZATION_PROMPT_PATH",
    )
    llm_advertisement_prompt_path: Path = Field(
        default=Path(__file__).resolve().parents[2] / "prompts/llm_advertisement.md",
        alias="LLM_ADVERTISEMENT_PROMPT_PATH",
    )
    _vlm_description_prompt: str = PrivateAttr()
    _llm_normalization_prompt: str = PrivateAttr()
    _llm_advertisement_prompt: str = PrivateAttr()

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        populate_by_name=True,
    )

    def model_post_init(self, context: object, /) -> None:
        try:
            prompt = self.vlm_description_prompt_path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            error_message = f"Unable to read VLM description prompt: {self.vlm_description_prompt_path}"
            raise ValueError(error_message) from exc

        if not prompt:
            error_message = "VLM description prompt must not be blank"
            raise ValueError(error_message)

        self._vlm_description_prompt = prompt
        try:
            normalization_prompt = self.llm_normalization_prompt_path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            error_message = f"Unable to read LLM normalization prompt: {self.llm_normalization_prompt_path}"
            raise ValueError(error_message) from exc

        if not normalization_prompt:
            error_message = "LLM normalization prompt must not be blank"
            raise ValueError(error_message)
        self._llm_normalization_prompt = normalization_prompt
        try:
            advertisement_prompt = self.llm_advertisement_prompt_path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            error_message = f"Unable to read LLM advertisement prompt: {self.llm_advertisement_prompt_path}"
            raise ValueError(error_message) from exc
        if not advertisement_prompt:
            error_message = "LLM advertisement prompt must not be blank"
            raise ValueError(error_message)
        self._llm_advertisement_prompt = advertisement_prompt

    @property
    def vlm_description_prompt(self) -> str:
        return self._vlm_description_prompt

    @property
    def llm_normalization_prompt(self) -> str:
        return self._llm_normalization_prompt

    @property
    def llm_advertisement_prompt(self) -> str:
        return self._llm_advertisement_prompt


@lru_cache
def get_settings() -> Settings:
    return Settings()
