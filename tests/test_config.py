from pathlib import Path

import pytest
import yaml
from app.core.config import Settings
from pydantic import ValidationError

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_settings_loads_and_trims_vlm_description_prompt(tmp_path: Path) -> None:
    prompt_path = tmp_path / "prompt.md"
    prompt_path.write_text("\n# Describe image\n\nUse objective detail.\n\n", encoding="utf-8")

    settings = Settings(VLM_DESCRIPTION_PROMPT_PATH=prompt_path)

    assert settings.vlm_description_prompt_path == prompt_path
    assert settings.vlm_description_prompt == "# Describe image\n\nUse objective detail."


def test_settings_loads_vlm_description_prompt_path_from_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompt_path = tmp_path / "prompt.md"
    prompt_path.write_text("Describe from environment.", encoding="utf-8")
    monkeypatch.setenv("VLM_DESCRIPTION_PROMPT_PATH", str(prompt_path))

    settings = Settings()

    assert settings.vlm_description_prompt_path == prompt_path
    assert settings.vlm_description_prompt == "Describe from environment."


def test_settings_loads_vlm_description_prompt_path_from_dotenv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompt_path = tmp_path / "prompt.md"
    prompt_path.write_text("Describe from dotenv.", encoding="utf-8")
    (tmp_path / ".env").write_text(
        f'VLM_DESCRIPTION_PROMPT_PATH="{prompt_path}"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    settings = Settings()

    assert settings.vlm_description_prompt_path == prompt_path
    assert settings.vlm_description_prompt == "Describe from dotenv."


def test_docker_compose_forwards_vlm_description_prompt_path() -> None:
    compose = yaml.safe_load((PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))

    assert compose["x-app-environment"]["VLM_DESCRIPTION_PROMPT_PATH"] == (
        "${VLM_DESCRIPTION_PROMPT_PATH:-prompts/vlm_description.md}"
    )
    assert compose["x-app-environment"]["LLM_ADVERTISEMENT_PROMPT_PATH"] == (
        "${LLM_ADVERTISEMENT_PROMPT_PATH:-prompts/llm_advertisement.md}"
    )


def test_settings_loads_advertisement_prompt(tmp_path: Path) -> None:
    prompt_path = tmp_path / "advertisement.md"
    prompt_path.write_text("\nGenerate final description.\n", encoding="utf-8")

    settings = Settings(LLM_ADVERTISEMENT_PROMPT_PATH=prompt_path)

    assert settings.llm_advertisement_prompt == "Generate final description."


def test_settings_rejects_missing_vlm_description_prompt_file(tmp_path: Path) -> None:
    prompt_path = tmp_path / "missing.md"

    with pytest.raises(ValidationError, match="Unable to read VLM description prompt"):
        Settings(VLM_DESCRIPTION_PROMPT_PATH=prompt_path)


def test_settings_rejects_blank_vlm_description_prompt_file(tmp_path: Path) -> None:
    prompt_path = tmp_path / "prompt.md"
    prompt_path.write_text(" \n\t", encoding="utf-8")

    with pytest.raises(ValidationError, match="VLM description prompt must not be blank"):
        Settings(VLM_DESCRIPTION_PROMPT_PATH=prompt_path)


def test_settings_exposes_image_processing_worker_defaults() -> None:
    settings = Settings()

    assert settings.redis_url == "redis://localhost:6379/0"
    assert settings.image_processing_max_attempts == 3
    assert settings.image_processing_retry_initial_delay_seconds == 10
    assert settings.image_processing_retry_max_delay_seconds == 30
    assert settings.image_processing_reconcile_interval_seconds == 5
    assert settings.image_processing_stale_timeout_seconds == 600


def test_settings_exposes_logging_defaults() -> None:
    settings = Settings()

    assert settings.log_level == "INFO"
    assert settings.log_format == "console"
    assert settings.service_name == "diplome"
    assert settings.environment == "development"


def test_docker_compose_configures_json_logging_per_service() -> None:
    compose = yaml.safe_load((PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))

    assert compose["x-app-environment"]["LOG_FORMAT"] == "${LOG_FORMAT:-json}"
    assert compose["services"]["web"]["environment"]["SERVICE_NAME"] == "diplome-web"
    assert compose["services"]["worker"]["environment"]["SERVICE_NAME"] == "diplome-worker"
