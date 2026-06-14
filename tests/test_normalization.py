import json
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletion
from pydantic import ValidationError

from app.core.config import Settings
from app.schemas.normalization import (
    ExtractedVLMAttributes,
    NormalizationInput,
    NormalizedImageAttributes,
    Quality,
    RoomType,
)
from app.services.llm_normalizer import (
    InvalidNormalizationResponseError,
    OpenRouterNormalizerClient,
)
from app.services.vlm_attributes import parse_vlm_attributes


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
        is_real_estate=True,
        room_type=RoomType.LIVING_ROOM_KITCHEN,
        visible_features=[" светлый диван ", "светлый диван", "оранжевое кресло"],
        quality=Quality.EURO,
        style="modern",
    )

    assert attributes.room_type is RoomType.LIVING_ROOM_KITCHEN
    assert attributes.is_real_estate is True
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
        "is_real_estate": True,
        "room_type": None,
        "visible_features": [],
        "quality": None,
        "style": None,
    }
    payload[field] = value

    with pytest.raises(ValidationError):
        NormalizedImageAttributes.model_validate(payload)


def test_parse_vlm_attributes_extracts_exact_rows() -> None:
    description = """Here is the assessment.
|is_real_estate: True|
|room_type: living room|
|furniture: sofa, dining table, chairs|
|quality: high, with a clean design|
|details: modern decor, large windows|
"""

    attributes = parse_vlm_attributes(description)

    assert attributes == ExtractedVLMAttributes(
        is_real_estate=True,
        room_type="living room",
        furniture="sofa, dining table, chairs",
        quality="high, with a clean design",
        details="modern decor, large windows",
    )


def test_parse_vlm_attributes_is_best_effort_and_last_valid_duplicate_wins() -> None:
    description = """|is_real_estate: yes|
|room_type: None|
|room_type: kitchen|
|furniture: null|
|quality: |
|Details: ignored|
|unknown: ignored|
"""

    attributes = parse_vlm_attributes(description)

    assert attributes == ExtractedVLMAttributes(
        is_real_estate=False,
        room_type="kitchen",
        furniture=None,
        quality=None,
        details=None,
    )


def test_normalized_attributes_defaults_legacy_missing_is_real_estate_to_false() -> None:
    attributes = NormalizedImageAttributes.model_validate(
        {
            "room_type": "living_room",
            "visible_features": ["диван"],
            "quality": "standard",
            "style": None,
        }
    )

    assert attributes.is_real_estate is False
    assert "is_real_estate" in NormalizedImageAttributes.model_json_schema()["required"]


@pytest.mark.asyncio
async def test_openrouter_normalizer_sends_description_and_extracted_attributes_and_validates_result(
    tmp_path: Path,
) -> None:
    prompt_path = tmp_path / "normalization.md"
    prompt_path.write_text("Normalize visible room attributes.", encoding="utf-8")
    calls: list[dict] = []

    class FakeCompletions:
        async def create(self, **kwargs):
            calls.append(kwargs)
            content = json.dumps(
                {
                    "is_real_estate": True,
                    "room_type": "living_room",
                    "visible_features": ["диван"],
                    "quality": "standard",
                    "style": None,
                }
            )
            return chat_completion(content)

    client = OpenRouterNormalizerClient(
        settings=Settings(
            OPENROUTER_API_KEY="test-key",
            LLM_NORMALIZATION_PROMPT_PATH=prompt_path,
        ),
        openai_client=cast(
            "AsyncOpenAI",
            SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions())),
        ),
    )

    normalization_input = NormalizationInput(
        description="A room with a sofa.",
        attributes=ExtractedVLMAttributes(is_real_estate=True, furniture="sofa"),
    )
    attributes, raw_response = await client.normalize(normalization_input)

    assert attributes.is_real_estate is True
    assert attributes.room_type is RoomType.LIVING_ROOM
    assert raw_response["choices"]
    assert calls[0]["messages"] == [
        {"role": "system", "content": "Normalize visible room attributes."},
        {
            "role": "user",
            "content": (
                '{"description":"A room with a sofa.",'
                '"attributes":{"is_real_estate":true,"room_type":null,"furniture":"sofa","quality":null,"details":null}}'
            ),
        },
    ]
    assert calls[0]["response_format"]["type"] == "json_schema"


def test_openrouter_normalizer_rejects_missing_message_content() -> None:
    response = chat_completion(None)

    with pytest.raises(InvalidNormalizationResponseError, match="did not include normalized attributes"):
        OpenRouterNormalizerClient._parse_response(response)
