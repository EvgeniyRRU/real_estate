import json
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletion
from pydantic import ValidationError

from app.core.config import Settings
from app.schemas.normalization import NormalizedImageAttributes, Quality, RoomType
from app.services.llm_normalizer import (
    InvalidNormalizationResponseError,
    OpenRouterNormalizerClient,
)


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


def test_normalized_attributes_validate_and_deduplicate_features() -> None:
    attributes = NormalizedImageAttributes(
        room_type=RoomType.LIVING_ROOM_KITCHEN,
        visible_features=[" светлый диван ", "светлый диван", "оранжевое кресло"],
        quality=Quality.EURO,
        style="modern",
    )

    assert attributes.room_type is RoomType.LIVING_ROOM_KITCHEN
    assert attributes.quality is Quality.EURO
    assert attributes.visible_features == ["светлый диван", "оранжевое кресло"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("room_type", "spaceship"),
        ("quality", "luxury-ish"),
        ("visible_features", [""]),
    ],
)
def test_normalized_attributes_reject_invalid_values(field: str, value: object) -> None:
    payload = {
        "room_type": None,
        "visible_features": [],
        "quality": None,
        "style": None,
    }
    payload[field] = value

    with pytest.raises(ValidationError):
        NormalizedImageAttributes.model_validate(payload)


@pytest.mark.asyncio
async def test_openrouter_normalizer_sends_only_description_and_validates_result(tmp_path: Path) -> None:
    prompt_path = tmp_path / "normalization.md"
    prompt_path.write_text("Normalize visible room attributes.", encoding="utf-8")
    calls: list[dict] = []

    class FakeCompletions:
        async def create(self, **kwargs):
            calls.append(kwargs)
            content = json.dumps(
                {
                    "room_type": "living_room",
                    "visible_features": ["диван"],
                    "quality": "standard",
                    "style": None,
                }
            )
            return chat_completion(content)

    client = OpenRouterNormalizerClient(
        settings=Settings(LLM_NORMALIZATION_PROMPT_PATH=prompt_path),
        openai_client=cast(
            "AsyncOpenAI",
            SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions())),
        ),
    )

    attributes, raw_response = await client.normalize("A room with a sofa.")

    assert attributes.room_type is RoomType.LIVING_ROOM
    assert raw_response["choices"]
    assert calls[0]["messages"] == [
        {"role": "system", "content": "Normalize visible room attributes."},
        {"role": "user", "content": '{"description":"A room with a sofa."}'},
    ]
    assert calls[0]["response_format"]["type"] == "json_schema"


def test_openrouter_normalizer_rejects_missing_message_content() -> None:
    response = chat_completion(None)

    with pytest.raises(InvalidNormalizationResponseError, match="did not include normalized attributes"):
        OpenRouterNormalizerClient._parse_response(response)
