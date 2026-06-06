from functools import lru_cache
from pathlib import Path

from pydantic import Field, PrivateAttr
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
    vlm_description_prompt_path: Path = Field(
        default=Path("prompts/vlm_description.md"),
        alias="VLM_DESCRIPTION_PROMPT_PATH",
    )
    _vlm_description_prompt: str = PrivateAttr()

    model_config = SettingsConfigDict(populate_by_name=True)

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

    @property
    def vlm_description_prompt(self) -> str:
        return self._vlm_description_prompt


@lru_cache
def get_settings() -> Settings:
    return Settings()
