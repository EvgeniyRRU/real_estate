from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletion

from app.core.config import Settings
from app.schemas.advertisement_generation import AdvertisementGenerationInput, AdvertisementPhotoAttributes
from app.schemas.normalization import Quality, RoomType
from app.services.advertisement_llm import InvalidAdvertisementResponseError, OpenRouterAdvertisementClient


def chat_completion(content: str | None) -> ChatCompletion:
    return ChatCompletion.model_validate(
        {
            "id": "chatcmpl-test",
            "choices": [
                {
                    "finish_reason": "stop",
                    "index": 0,
                    "message": {"content": content, "role": "assistant"},
                }
            ],
            "created": 0,
            "model": "test-model",
            "object": "chat.completion",
        }
    )


@pytest.mark.asyncio
async def test_openrouter_advertisement_client_sends_snapshot_and_returns_description(tmp_path: Path) -> None:
    prompt_path = tmp_path / "advertisement.md"
    prompt_path.write_text("Generate advertisement.", encoding="utf-8")
    calls: list[dict] = []

    class FakeCompletions:
        async def create(self, **kwargs):
            calls.append(kwargs)
            return chat_completion("Светлая квартира с современной гостиной.")

    client = OpenRouterAdvertisementClient(
        settings=Settings(
            OPENROUTER_API_KEY="test-key",
            LLM_ADVERTISEMENT_PROMPT_PATH=prompt_path,
        ),
        openai_client=cast("AsyncOpenAI", SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))),
    )
    generation_input = AdvertisementGenerationInput(
        real_estate_name="Apartment",
        photos=[
            AdvertisementPhotoAttributes(
                normalization_job_id=4,
                room_type=RoomType.LIVING_ROOM,
                visible_features=["диван"],
                quality=Quality.STANDARD,
                style="modern",
            )
        ],
    )

    description, raw_response = await client.generate(generation_input)

    assert description == "Светлая квартира с современной гостиной."
    assert raw_response["choices"]
    assert calls[0]["messages"] == [
        {"role": "system", "content": "Generate advertisement."},
        {"role": "user", "content": generation_input.model_dump_json()},
    ]


def test_openrouter_advertisement_client_rejects_blank_response() -> None:
    with pytest.raises(InvalidAdvertisementResponseError, match="non-empty advertisement"):
        OpenRouterAdvertisementClient._parse_response(chat_completion("  "))
