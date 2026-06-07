from pathlib import Path

import pytest
from app.core.config import Settings
from pydantic import ValidationError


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


def test_settings_rejects_missing_vlm_description_prompt_file(tmp_path: Path) -> None:
    prompt_path = tmp_path / "missing.md"

    with pytest.raises(ValidationError, match="Unable to read VLM description prompt"):
        Settings(VLM_DESCRIPTION_PROMPT_PATH=prompt_path)


def test_settings_rejects_blank_vlm_description_prompt_file(tmp_path: Path) -> None:
    prompt_path = tmp_path / "prompt.md"
    prompt_path.write_text(" \n\t", encoding="utf-8")

    with pytest.raises(ValidationError, match="VLM description prompt must not be blank"):
        Settings(VLM_DESCRIPTION_PROMPT_PATH=prompt_path)
