from pathlib import Path

import pytest

from app.core.config import Settings
from app.services.vlm import OpenRouterVLMClient


DUMMY_DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/unused"


@pytest.mark.asyncio
async def test_openrouter_vlm_client_sends_base64_image_and_extracts_description(
    tmp_path: Path,
) -> None:
    captured: dict = {}

    class FakeCompletion:
        choices = [type("Choice", (), {"message": type("Message", (), {"content": "A red square."})()})()]

        def model_dump(self, mode: str) -> dict:
            captured["model_dump_mode"] = mode
            return {"choices": [{"message": {"content": "A red square."}}]}

    class FakeCompletions:
        async def create(self, model: str, messages: list[dict]):
            captured["model"] = model
            captured["messages"] = messages
            return FakeCompletion()

    class FakeOpenAIClient:
        chat = type("Chat", (), {"completions": FakeCompletions()})()

    image_path = tmp_path / "square.png"
    image_path.write_bytes(b"\x89PNGdata")
    prompt_path = tmp_path / "prompt.md"
    prompt_path.write_text("Describe the image.", encoding="utf-8")
    client = OpenRouterVLMClient(
        settings=Settings(
            DATABASE_URL=DUMMY_DATABASE_URL,
            OPENROUTER_API_KEY="test-key",
            OPENROUTER_BASE_URL="https://openrouter.ai/api/v1",
            OPENROUTER_VLM_MODEL="openai/gpt-4.1-mini",
            VLM_DESCRIPTION_PROMPT_PATH=prompt_path,
        ),
        openai_client=FakeOpenAIClient(),
    )

    description, raw_response = await client.describe_image(image_path, "image/png")

    assert description == "A red square."
    assert raw_response == {"choices": [{"message": {"content": "A red square."}}]}
    assert captured["model"] == "openai/gpt-4.1-mini"
    assert captured["model_dump_mode"] == "json"
    assert captured["messages"][0]["content"][0]["text"] == "Describe the image."
    image_url = captured["messages"][0]["content"][1]["image_url"]["url"]
    assert image_url.startswith("data:image/png;base64,")
