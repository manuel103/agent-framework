"""OpenAI implementation of `LLMClient`.

Uses the Chat Completions API with `response_format` set to a JSON schema
(strict mode). Anthropic-specific knobs — `cache_control`, adaptive
thinking — are silently dropped; the system prompt is sent as a regular
system message.

OpenAI's reasoning models (`o3`, `o3-mini`, `o1`) have a separate
`reasoning_effort` parameter that maps roughly to Anthropic's `effort`.
We forward it when the model name starts with `o`. For non-reasoning
models (`gpt-4o`, etc.) `effort` is ignored.

Note: this implementation deliberately does NOT support the new
Responses API. Chat Completions is the better-documented, more stable
target for now. If you want to use a model that's Responses-only, add a
second client class.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from llm.client import LLMClient
from llm.errors import LLMAuthError, LLMClientError, LLMRateLimitError
from llm.models import LLMCompletion, LLMUsage

log = logging.getLogger(__name__)


# Effort → reasoning_effort mapping for o-series models.
_EFFORT_MAP = {"low": "low", "medium": "medium", "high": "high"}


# Per-model output-token ceilings. Agents (especially CodeWriter) ask
# for whatever they might need (32K); OpenAI returns a 400 when the
# request exceeds the model's hard limit. Clamp here so the agent stays
# provider-agnostic.
#
# When the model isn't in the table we leave the value untouched and
# trust OpenAI to surface a clear error — that's better than silently
# capping at a guess.
_MAX_OUTPUT_TOKENS: dict[str, int] = {
    # Chat models: 16K cap as of 2026-05.
    "gpt-4o": 16384,
    "gpt-4o-mini": 16384,
    "gpt-4-turbo": 4096,
    # Reasoning models: very large (100K+) but each model varies. Conservative
    # ceiling that won't bite typical agent calls.
    "o1": 100_000,
    "o1-mini": 65_536,
    "o3": 100_000,
    "o3-mini": 100_000,
    "o4-mini": 100_000,
}


def _clamp_max_tokens(model: str, requested: int) -> int:
    """Clamp `requested` to the model's known ceiling. Falls through to
    `requested` for unknown models."""
    name = model.lower()
    # Exact match first; then prefix-match (handles dated variants like
    # `gpt-4o-2024-08-06`).
    cap = _MAX_OUTPUT_TOKENS.get(name)
    if cap is None:
        for prefix, value in _MAX_OUTPUT_TOKENS.items():
            if name.startswith(prefix):
                cap = value
                break
    if cap is None or requested <= cap:
        return requested
    log.info(
        "openai: clamping max_tokens %d -> %d for model %s", requested, cap, model
    )
    return cap


class OpenAIClient(LLMClient):
    def __init__(
        self,
        *,
        api_key: str | None,
        model: str,
        effort: str = "high",
        inner: Any | None = None,
    ) -> None:
        # Import lazily so users on Anthropic-only setups don't need
        # `openai` installed just to import `llm`.
        try:
            import openai  # noqa: PLC0415
        except ImportError as exc:  # pragma: no cover
            raise LLMClientError(
                "openai SDK not installed; add `openai>=1.50` to dependencies "
                "or stick with `anthropic/*` model ids"
            ) from exc

        self._openai = openai
        self._inner = inner if inner is not None else openai.OpenAI(api_key=api_key)
        self._model = model
        self._effort = _EFFORT_MAP.get(effort, "high")

    @property
    def model(self) -> str:
        return self._model

    @property
    def provider(self) -> str:
        return "openai"

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        json_schema: dict[str, Any],
        max_tokens: int,
        stream: bool = False,
        schema_name: str = "Response",
    ) -> LLMCompletion:
        kwargs: dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "schema": json_schema,
                    "strict": True,
                },
            },
        }

        effective_max = _clamp_max_tokens(self._model, max_tokens)

        # Reasoning models use `max_completion_tokens` instead of
        # `max_tokens`, and `reasoning_effort` instead of `temperature`.
        if self._is_reasoning_model():
            kwargs["max_completion_tokens"] = effective_max
            kwargs["reasoning_effort"] = self._effort
        else:
            kwargs["max_tokens"] = effective_max

        # Stream mode aggregates internally so the caller gets the same
        # `LLMCompletion` shape either way. Avoids HTTP timeouts on large
        # outputs (CodeWriter).
        if stream:
            kwargs["stream"] = True
            kwargs["stream_options"] = {"include_usage": True}

        try:
            if stream:
                return self._complete_streamed(kwargs)
            response = self._inner.chat.completions.create(**kwargs)
        except self._openai.AuthenticationError as exc:
            raise LLMAuthError(f"openai auth: {exc}") from exc
        except self._openai.RateLimitError as exc:
            raise LLMRateLimitError(f"openai rate limit: {exc}") from exc
        except self._openai.APIError as exc:
            raise LLMClientError(f"openai api: {exc}") from exc

        return _completion_from_response(response, self._model)

    # ----- internals ---------------------------------------------------

    def _complete_streamed(self, kwargs: dict[str, Any]) -> LLMCompletion:
        chunks: list[str] = []
        usage: Any = None
        try:
            stream = self._inner.chat.completions.create(**kwargs)
            for event in stream:
                choices = getattr(event, "choices", None) or []
                if choices:
                    delta = getattr(choices[0], "delta", None)
                    if delta is not None and getattr(delta, "content", None):
                        chunks.append(delta.content)
                if getattr(event, "usage", None) is not None:
                    usage = event.usage
        except self._openai.AuthenticationError as exc:
            raise LLMAuthError(f"openai auth: {exc}") from exc
        except self._openai.RateLimitError as exc:
            raise LLMRateLimitError(f"openai rate limit: {exc}") from exc
        except self._openai.APIError as exc:
            raise LLMClientError(f"openai api: {exc}") from exc

        text = "".join(chunks)
        # Validate that we got JSON — OpenAI in strict mode should give
        # us JSON, but a malformed response is better caught here than
        # by the agent's parse step.
        try:
            json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMClientError(
                f"openai streamed response was not valid JSON: {text[:300]}"
            ) from exc

        return LLMCompletion(
            text=text,
            usage=_usage_from_openai(usage),
            model=self._model,
            raw=None,
        )

    def _is_reasoning_model(self) -> bool:
        # o-series reasoning models. New ones may appear; the prefix-match
        # is a pragmatic heuristic.
        name = self._model.lower()
        return name.startswith(("o1", "o3", "o4"))


# ----- helpers -----------------------------------------------------------


def _completion_from_response(response: Any, model: str) -> LLMCompletion:
    choices = getattr(response, "choices", None) or []
    if not choices:
        raise LLMClientError("openai response had no choices")
    message = getattr(choices[0], "message", None)
    text = getattr(message, "content", None) if message is not None else None
    if not isinstance(text, str):
        raise LLMClientError(
            f"openai message had no string content; got {type(text).__name__}"
        )
    return LLMCompletion(
        text=text,
        usage=_usage_from_openai(getattr(response, "usage", None)),
        model=model,
        raw=response,
    )


def _usage_from_openai(usage: Any) -> LLMUsage:
    if usage is None:
        return LLMUsage()
    # OpenAI surfaces `prompt_tokens_details.cached_tokens` for prompt-
    # cached input. Map that to our `cache_read_tokens` so observability
    # accounting stays consistent.
    cached = 0
    details = getattr(usage, "prompt_tokens_details", None)
    if details is not None:
        cached = getattr(details, "cached_tokens", 0) or 0
    return LLMUsage(
        input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
        output_tokens=getattr(usage, "completion_tokens", 0) or 0,
        cache_read_tokens=cached,
        cache_write_tokens=0,
    )
