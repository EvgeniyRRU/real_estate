"""VLM client integrations for image description generation."""

import base64
from pathlib import Path
from typing import Any, Protocol, cast

import anyio
from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI

from app.core.config import Settings

SERVER_ERROR_STATUS = 500

type JSONValue = str | int | float | bool | None | list[JSONValue] | dict[str, JSONValue]
type JSONObject = dict[str, JSONValue]


class TransientVLMError(RuntimeError):
    """Raised when a VLM request can reasonably be retried."""


class VLMClient(Protocol):
    """Protocol for clients that can generate descriptions for image files."""

    async def describe_image(self, image_path: Path, content_type: str) -> tuple[str, JSONObject]:
        """
        Generate a text description for an image file.

        Args:
            image_path (Path): Filesystem path to the image bytes that should be
                described.
            content_type (str): MIME content type for the image, used when
                sending the file to the provider.

        Returns:
            tuple[str, Any]: A two-item tuple containing the generated
            description text and the provider-specific raw response payload.

        """
        raise NotImplementedError


class OpenRouterVLMClient:
    """
    OpenRouter-backed client for describing images with a VLM.

    The client reads image bytes from disk, encodes them as a data URL, and
    sends them to the configured OpenRouter chat completions endpoint using the
    model and prompt from application settings.

    Attributes:
        settings (Settings): Application settings containing OpenRouter
            credentials, endpoint, model, and prompt configuration.
        openai_client (Any): OpenAI SDK-compatible client object with
            ``chat.completions.create``.

    """

    def __init__(self, settings: Settings, openai_client: Any | None = None) -> None:
        """
        Initialize the OpenRouter VLM client.

        Args:
            settings (Settings): Application settings used to configure
                OpenRouter authentication, base URL, model, and prompt.
            openai_client (Any | None): Optional OpenAI SDK-compatible client to
                use for requests. When omitted, a new ``OpenAI`` client is
                created for the configured OpenRouter base URL.

        """
        self._settings = settings
        self._openai_client = openai_client

    async def describe_image(self, image_path: Path, content_type: str) -> tuple[str, JSONObject]:
        """
        Generate an image description through OpenRouter.

        Args:
            image_path (Path): Filesystem path to the image bytes that should be
                read, base64-encoded, and sent to OpenRouter.
            content_type (str): MIME content type included in the generated data
                URL for the image payload.

        Returns:
            tuple[str, Any]: A two-item tuple containing the generated
            description text and the full decoded OpenRouter JSON response.

        Raises:
            ValueError: If ``OPENROUTER_API_KEY`` is not configured or the
                OpenRouter response does not contain a non-empty description.
            OSError: If the image file cannot be read from ``image_path``.
            openai.APIError: If OpenRouter returns an API error through the
                OpenAI SDK.
            AttributeError: If the response does not match the expected chat
                completions response shape.

        """
        if not self._settings.openrouter_api_key:
            error_message = "OPENROUTER_API_KEY is required to process images"
            raise ValueError(error_message)

        image_bytes = await anyio.Path(image_path).read_bytes()
        encoded_image = base64.b64encode(image_bytes).decode("ascii")
        data_url = f"data:{content_type};base64,{encoded_image}"
        client = self._openai_client or AsyncOpenAI(
            base_url=self._settings.openrouter_base_url,
            api_key=self._settings.openrouter_api_key,
        )
        try:
            response = await client.chat.completions.create(
                model=self._settings.openrouter_vlm_model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": self._settings.vlm_description_prompt,
                            },
                            {
                                "type": "image_url",
                                "image_url": {"url": data_url},
                            },
                        ],
                    },
                ],
            )
        except (APIConnectionError, APITimeoutError) as exc:
            raise TransientVLMError(str(exc)) from exc
        except APIStatusError as exc:
            if exc.status_code in {408, 409, 429} or exc.status_code >= SERVER_ERROR_STATUS:
                raise TransientVLMError(str(exc)) from exc
            raise
        raw_response = cast("JSONObject", response.model_dump(mode="json"))
        description = response.choices[0].message.content
        if not isinstance(description, str) or not description:
            error_message = "OpenRouter response did not include a description"
            raise ValueError(error_message)

        return description, raw_response
