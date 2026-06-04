from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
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
    vlm_description_prompt: str = Field(
        default="Describe this image in concise, objective detail.",
        alias="VLM_DESCRIPTION_PROMPT",
    )

    model_config = SettingsConfigDict(populate_by_name=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
