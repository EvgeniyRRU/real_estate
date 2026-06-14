"""OpenRouter integration for structured image-description normalization."""

from typing import Protocol, cast

from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI
from openai.types.chat import ChatCompletion
from pydantic import ValidationError

from app.core.config import Settings
from app.schemas.normalization import NormalizationInput, NormalizedImageAttributes
from app.services.vlm import SERVER_ERROR_STATUS, TransientVLMError

type JSONValue = str | int | float | bool | None | list[JSONValue] | dict[str, JSONValue]
type JSONObject = dict[str, JSONValue]


class NormalizerClient(Protocol):
    """
    Define the client contract for structured description normalization.

    Implementations receive the description text and attributes extracted from
    a preceding VLM stage and convert them into validated real-estate
    attributes. Provider-specific response data is returned separately so
    callers can persist it for auditing without making it part of the normalized
    business result.

    """

    async def normalize(self, normalization_input: NormalizationInput) -> tuple[NormalizedImageAttributes, JSONObject]:
        """
        Normalize one VLM-generated image description.

        Args:
            normalization_input: Raw VLM description and attributes extracted
                from its structured result rows.

        Returns:
            A tuple containing the validated normalized attributes and the
            provider-specific raw response payload.

        Raises:
            TransientVLMError: If a temporary provider or network failure means
                the request can reasonably be retried.
            InvalidNormalizationResponseError: If the provider response cannot
                be validated as normalized image attributes.

        """
        raise NotImplementedError


class InvalidNormalizationResponseError(ValueError):
    """
    Indicate that a provider response is not a valid normalization result.

    This error represents a deterministic response-format or schema-validation
    failure. The provider request completed, but its message content could not
    be parsed into :class:`NormalizedImageAttributes`.

    """


class OpenRouterNormalizerClient:
    """
    Normalize VLM descriptions through OpenRouter chat completions.

    The client sends the configured normalization prompt as a system message
    and the source VLM description plus extracted attributes as a JSON user
    message. It requests strict structured output using the JSON schema generated from
    :class:`NormalizedImageAttributes`, validates the returned message content,
    and preserves the complete provider response for auditing.

    The existing OpenRouter API key and base URL are shared with image
    processing, while the normalization model and prompt are configured
    independently.

    Attributes:
        _settings: Application settings containing OpenRouter credentials,
            endpoint, model, and normalization prompt.
        _openai_client: Optional OpenAI-compatible async client supplied for
            dependency injection. A configured :class:`AsyncOpenAI` client is
            created when this value is ``None``.

    """

    def __init__(self, settings: Settings, openai_client: AsyncOpenAI | None = None) -> None:
        """
        Initialize the OpenRouter normalization client.

        Args:
            settings: Application settings used to configure OpenRouter and the
                normalization request.
            openai_client: Optional OpenAI-compatible async client. Tests and
                alternative transports can inject a client implementing
                ``chat.completions.create``.

        """
        self._settings = settings
        self._openai_client = openai_client

    async def normalize(self, normalization_input: NormalizationInput) -> tuple[NormalizedImageAttributes, JSONObject]:
        """
        Request and validate normalized attributes for a VLM description.

        The request requires OpenRouter to return strict JSON matching the
        ``NormalizedImageAttributes`` schema. The supplied description and
        extracted attributes are included in the user payload; the preceding
        VLM provider envelope is intentionally excluded.

        Args:
            normalization_input: Raw VLM description and extracted attributes.

        Returns:
            A tuple containing the validated normalized attributes and the full
            JSON-serializable OpenRouter response.

        Raises:
            ValueError: If the OpenRouter API key is not configured.
            TransientVLMError: If OpenRouter times out, cannot be reached, or
                returns a retryable HTTP status such as 408, 409, 429, or a
                server error.
            APIStatusError: If OpenRouter returns a non-retryable HTTP error.
            InvalidNormalizationResponseError: If the response message is
                missing, malformed, or does not satisfy the normalized
                attributes schema.
            AttributeError: If the provider response does not expose the
                expected OpenAI chat-completions response shape.

        """
        response = await self._request_normalization(normalization_input)
        return self._parse_response(response)

    async def _request_normalization(self, normalization_input: NormalizationInput) -> ChatCompletion:
        """
        Send one structured normalization request to OpenRouter.

        This method owns provider client creation, request construction, and
        translation of retryable OpenAI SDK errors into ``TransientVLMError``.

        Args:
            normalization_input: Raw VLM description and extracted attributes.

        Returns:
            The OpenAI-compatible chat-completions response object.

        Raises:
            ValueError: If the OpenRouter API key is not configured.
            TransientVLMError: If the provider request can reasonably be
                retried.
            APIStatusError: If OpenRouter returns a non-retryable HTTP error.

        """
        if not self._settings.openrouter_api_key:
            error_message = "OPENROUTER_API_KEY is required to normalize descriptions"
            raise ValueError(error_message)

        client = self._openai_client or AsyncOpenAI(
            base_url=self._settings.openrouter_base_url,
            api_key=self._settings.openrouter_api_key,
        )
        try:
            response = await client.chat.completions.create(
                model=self._settings.openrouter_llm_model,
                messages=[
                    {"role": "system", "content": self._settings.llm_normalization_prompt},
                    {
                        "role": "user",
                        "content": normalization_input.model_dump_json(),
                    },
                ],
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": "normalized_image_attributes",
                        "strict": True,
                        "schema": NormalizedImageAttributes.model_json_schema(),
                    },
                },
                temperature=0,
            )
        except (APIConnectionError, APITimeoutError) as exc:
            raise TransientVLMError(str(exc)) from exc
        except APIStatusError as exc:
            if exc.status_code in {408, 409, 429} or exc.status_code >= SERVER_ERROR_STATUS:
                raise TransientVLMError(str(exc)) from exc
            raise
        return response

    @staticmethod
    def _parse_response(response: ChatCompletion) -> tuple[NormalizedImageAttributes, JSONObject]:
        """
        Validate a provider response and preserve its raw audit payload.

        Args:
            response: OpenAI-compatible chat-completions response object.

        Returns:
            A tuple containing validated normalized attributes and the complete
            JSON-serializable provider response.

        Raises:
            InvalidNormalizationResponseError: If the response message cannot
                be parsed or does not satisfy the attributes schema.
            AttributeError: If the response does not expose the expected
                OpenAI-compatible response shape.

        """
        raw_response = cast("JSONObject", response.model_dump(mode="json"))
        content = response.choices[0].message.content
        if not isinstance(content, str) or not content:
            error_message = "OpenRouter response did not include normalized attributes"
            raise InvalidNormalizationResponseError(error_message)
        try:
            return NormalizedImageAttributes.model_validate_json(content), raw_response
        except (ValidationError, ValueError, TypeError) as exc:
            raise InvalidNormalizationResponseError(str(exc)) from exc
