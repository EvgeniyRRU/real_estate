"""
Provide OpenRouter integration for final advertisement generation.

The client sends a validated real-estate snapshot to an OpenAI-compatible chat
completion endpoint, returns the generated plain-text advertisement, and
preserves the complete provider response for diagnostics and auditing.
"""

from typing import Protocol, cast

from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI
from openai.types.chat import ChatCompletion

from app.core.config import Settings
from app.schemas.advertisement_generation import AdvertisementGenerationInput
from app.services.vlm import SERVER_ERROR_STATUS, JSONObject, TransientVLMError


class AdvertisementClient(Protocol):
    """
    Define the client contract for final advertisement generation.

    Implementations receive a real-estate name and ordered attributes from
    photos previously classified as real estate. The generated advertisement is
    returned separately from the provider-specific response payload so callers
    can persist business output and audit data independently.

    """

    async def generate(self, generation_input: AdvertisementGenerationInput) -> tuple[str, JSONObject]:
        """
        Generate a final advertisement from normalized photo attributes.

        Args:
            generation_input: Real-estate name and ordered normalized attributes
                for eligible photos.

        Returns:
            A tuple containing non-empty advertisement text and the
            provider-specific raw response payload.

        Raises:
            TransientVLMError: If a temporary provider or network failure means
                the request can reasonably be retried.
            InvalidAdvertisementResponseError: If the provider response does not
                contain non-empty advertisement text.

        """
        raise NotImplementedError


class InvalidAdvertisementResponseError(ValueError):
    """
    Indicate that a provider response contains no usable advertisement text.

    This error represents a deterministic response-format failure. The provider
    request completed, but its first chat-completion message was absent, was not
    text, or contained only whitespace.

    """


class OpenRouterAdvertisementClient:
    """
    Generate final real-estate advertisements through OpenRouter.

    The client sends the configured advertisement prompt as a system message
    and the validated ``AdvertisementGenerationInput`` JSON as a user message.
    Advertisement output is intentionally requested as plain text because its
    final style and format are controlled by the replaceable prompt rather than
    a structured response schema.

    Retryable OpenAI SDK failures are translated into ``TransientVLMError`` so
    the durable generation service can schedule another attempt. The complete
    JSON-serializable provider response is retained alongside the generated
    text for diagnostics and auditing.

    Attributes:
        _settings: Application settings containing OpenRouter credentials,
            endpoint, model, and advertisement prompt.
        _openai_client: Optional OpenAI-compatible async client supplied for
            dependency injection. A configured ``AsyncOpenAI`` client is
            created when this value is ``None``.

    """

    def __init__(self, settings: Settings, openai_client: AsyncOpenAI | None = None) -> None:
        """
        Initialize the OpenRouter advertisement client.

        Args:
            settings: Application settings used to configure OpenRouter and the
                advertisement request.
            openai_client: Optional OpenAI-compatible async client. Tests and
                alternative transports can inject a client implementing
                ``chat.completions.create``.

        """
        self._settings = settings
        self._openai_client = openai_client

    async def generate(self, generation_input: AdvertisementGenerationInput) -> tuple[str, JSONObject]:
        """
        Request and validate final advertisement text from OpenRouter.

        The request serializes the complete validated generation input into the
        user message. The configured prompt is sent separately as the system
        message, allowing prompt changes without altering the persisted input
        schema or client implementation.

        Args:
            generation_input: Real-estate name and ordered eligible normalized
                photo attributes.

        Returns:
            A tuple containing trimmed, non-empty advertisement text and the
            complete JSON-serializable OpenRouter response.

        Raises:
            ValueError: If the OpenRouter API key is not configured.
            TransientVLMError: If OpenRouter times out, cannot be reached, or
                returns a retryable HTTP status such as 408, 409, 429, or a
                server error.
            APIStatusError: If OpenRouter returns a non-retryable HTTP error.
            InvalidAdvertisementResponseError: If the response message does not
                contain non-empty text.
            AttributeError: If the provider response does not expose the
                expected OpenAI chat-completions response shape.

        """
        if not self._settings.openrouter_api_key:
            error_message = "OPENROUTER_API_KEY is required to generate advertisements"
            raise ValueError(error_message)
        client = self._openai_client or AsyncOpenAI(
            base_url=self._settings.openrouter_base_url,
            api_key=self._settings.openrouter_api_key,
        )
        try:
            response = await client.chat.completions.create(
                model=self._settings.openrouter_llm_model,
                messages=[
                    {"role": "system", "content": self._settings.llm_advertisement_prompt},
                    {"role": "user", "content": generation_input.model_dump_json()},
                ],
                temperature=0.4,
            )
        except (APIConnectionError, APITimeoutError) as exc:
            raise TransientVLMError(str(exc)) from exc
        except APIStatusError as exc:
            if exc.status_code in {408, 409, 429} or exc.status_code >= SERVER_ERROR_STATUS:
                raise TransientVLMError(str(exc)) from exc
            raise
        return self._parse_response(response)

    @staticmethod
    def _parse_response(response: ChatCompletion) -> tuple[str, JSONObject]:
        """
        Validate advertisement text and preserve the raw provider response.

        Leading and trailing whitespace is removed from the business result,
        while the raw response remains unchanged for auditing. Only the first
        chat-completion choice is used, matching the single-result request
        contract.

        Args:
            response: OpenAI-compatible chat-completions response object.

        Returns:
            A tuple containing trimmed advertisement text and the complete
            JSON-serializable provider response.

        Raises:
            InvalidAdvertisementResponseError: If the first response choice has
                no non-empty text content.
            AttributeError: If the provider response does not expose the
                expected OpenAI-compatible response shape.

        """
        raw_response = cast("JSONObject", response.model_dump(mode="json"))
        content = response.choices[0].message.content
        if not isinstance(content, str) or not content.strip():
            error_message = "OpenRouter response did not include a non-empty advertisement"
            raise InvalidAdvertisementResponseError(error_message)
        return content.strip(), raw_response
