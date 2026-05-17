"""Resolve a `<provider>/<model>` identifier to a concrete `LLMClient`.

The factory is the single place that knows which provider classes exist
and which API key each one needs. Adding a new provider means:
  1. Implement `LLMClient` in `llm/<provider>_client.py`
  2. Wire it up in `make_client` below
  3. Add the API key field to `api.config.Settings`
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from llm.anthropic_client import AnthropicClient
from llm.client import LLMClient
from llm.errors import LLMClientError
from llm.openai_client import OpenAIClient

if TYPE_CHECKING:
    from api.config import Settings


# Default `model_id` used by agents when no setting is supplied. Updating
# this is a global default-model bump.
DEFAULT_MODEL_ID = "anthropic/claude-opus-4-7"


def make_client(
    model_id: str,
    settings: Settings,
    *,
    effort: str = "high",
) -> LLMClient:
    """Parse `<provider>/<model>` and construct the appropriate client.

    Raises `LLMClientError` for unknown providers or missing API keys —
    those should fail loud at startup, not on the first request.
    """
    if "/" not in model_id:
        raise LLMClientError(
            f"model_id {model_id!r} is missing provider prefix; "
            "expected '<provider>/<model>' (e.g. 'anthropic/claude-opus-4-7')"
        )
    provider, model = model_id.split("/", 1)
    provider = provider.lower().strip()
    model = model.strip()
    if not model:
        raise LLMClientError(f"model_id {model_id!r} has empty model name")

    if provider == "anthropic":
        if not settings.anthropic_api_key:
            raise LLMClientError(
                "anthropic provider selected but ANTHROPIC_API_KEY is unset"
            )
        return AnthropicClient(
            api_key=settings.anthropic_api_key,
            model=model,
            effort=effort,
        )

    if provider == "openai":
        if not settings.openai_api_key:
            raise LLMClientError(
                "openai provider selected but OPENAI_API_KEY is unset"
            )
        return OpenAIClient(
            api_key=settings.openai_api_key,
            model=model,
            effort=effort,
        )

    raise LLMClientError(
        f"unknown provider {provider!r} in model_id {model_id!r}; "
        f"supported: anthropic, openai"
    )
