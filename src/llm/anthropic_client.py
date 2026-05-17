"""Anthropic implementation of `LLMClient`.

Preserves the Anthropic-specific features the original agents used:
  * **Prompt caching**: `system` is wrapped with `cache_control: ephemeral`
    so the system prompt is cached for ~80% input-cost savings on repeats
    (huge for CodeWriter, which re-issues the same system on every retry).
  * **Adaptive thinking**: `thinking={"type": "adaptive"}` lets Claude use
    extended thinking when the task benefits.
  * **Structured output**: `output_config.format.json_schema` constrains
    the model to emit valid JSON matching the schema.
  * **Streaming**: used for big-output agents (CodeWriter) to avoid SDK
    HTTP timeouts when `max_tokens` is high.
"""
from __future__ import annotations

import logging
from typing import Any

import anthropic

from llm.client import LLMClient
from llm.errors import LLMAuthError, LLMClientError, LLMRateLimitError
from llm.models import LLMCompletion, LLMUsage

log = logging.getLogger(__name__)


# Effort levels Anthropic accepts on `output_config.effort` — kept as a
# constant so the factory can validate before sending.
EFFORT_LEVELS = ("low", "medium", "high")


# JSON-Schema keywords Anthropic's structured-output validator rejects.
# Agents write schemas to the "draft 2020-12-ish" subset; we strip these
# in the wire layer rather than asking every agent to be provider-aware.
# Anthropic's validator returns 400 with a clear message naming the key —
# add new keys here as they surface.
_ANTHROPIC_UNSUPPORTED_KEYS = (
    # Array constraints
    "maxItems",
    "minItems",
    # Number constraints
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "multipleOf",
    # String constraints — pre-emptively included; same family of "format
    # constraint" keys that Anthropic's validator tends to reject.
    "minLength",
    "maxLength",
    "pattern",
)


def _sanitize_anthropic_schema(schema: object) -> object:
    """Return a copy of `schema` with Anthropic-unsupported keys removed.

    Walks dicts + lists recursively. Doesn't mutate the input (the agent
    may reuse the schema across calls, and we'd otherwise re-strip an
    already-stripped schema — fine, but surprising)."""
    if isinstance(schema, dict):
        return {
            k: _sanitize_anthropic_schema(v)
            for k, v in schema.items()
            if k not in _ANTHROPIC_UNSUPPORTED_KEYS
        }
    if isinstance(schema, list):
        return [_sanitize_anthropic_schema(item) for item in schema]
    return schema


class AnthropicClient(LLMClient):
    def __init__(
        self,
        *,
        api_key: str | None,
        model: str,
        effort: str = "high",
        cache_system_prompt: bool = True,
        adaptive_thinking: bool = True,
        inner: Any | None = None,
    ) -> None:
        """`inner` is escape-hatch for tests: pass a stub `anthropic.Anthropic`
        and skip API-key handling. In production the factory always supplies
        `api_key` + `model`."""
        if effort not in EFFORT_LEVELS:
            raise ValueError(
                f"effort must be one of {EFFORT_LEVELS}, got {effort!r}"
            )
        self._inner = inner if inner is not None else anthropic.Anthropic(api_key=api_key)
        self._model = model
        self._effort = effort
        self._cache_system_prompt = cache_system_prompt
        self._adaptive_thinking = adaptive_thinking

    @property
    def model(self) -> str:
        return self._model

    @property
    def provider(self) -> str:
        return "anthropic"

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        json_schema: dict[str, Any],
        max_tokens: int,
        stream: bool = False,
        schema_name: str = "Response",  # noqa: ARG002 — unused on Anthropic
    ) -> LLMCompletion:
        system_blocks: list[dict[str, Any]] = [{"type": "text", "text": system}]
        if self._cache_system_prompt:
            system_blocks[0]["cache_control"] = {"type": "ephemeral"}

        # Strip schema keys Anthropic's validator rejects (e.g. maxItems).
        # OpenAI still gets the full schema via OpenAIClient.
        sanitized_schema = _sanitize_anthropic_schema(json_schema)

        kwargs: dict[str, Any] = {
            "model": self._model,
            "max_tokens": max_tokens,
            "system": system_blocks,
            "output_config": {
                "format": {"type": "json_schema", "schema": sanitized_schema},
                "effort": self._effort,
            },
            "messages": [{"role": "user", "content": user}],
        }
        if self._adaptive_thinking:
            kwargs["thinking"] = {"type": "adaptive"}

        try:
            if stream:
                with self._inner.messages.stream(**kwargs) as s:
                    response = s.get_final_message()
            else:
                response = self._inner.messages.create(**kwargs)
        except anthropic.AuthenticationError as exc:
            raise LLMAuthError(f"anthropic auth: {exc}") from exc
        except anthropic.RateLimitError as exc:
            raise LLMRateLimitError(f"anthropic rate limit: {exc}") from exc
        except anthropic.APIError as exc:
            raise LLMClientError(f"anthropic api: {exc}") from exc

        text = _extract_text(response)
        usage = _usage_from_response(response)
        return LLMCompletion(text=text, usage=usage, model=self._model, raw=response)


# ----- helpers -----------------------------------------------------------


def _extract_text(response: Any) -> str:
    """Pull the first text block from a Messages response."""
    content = getattr(response, "content", None) or []
    for block in content:
        if getattr(block, "type", None) == "text":
            return block.text
    stop_reason = getattr(response, "stop_reason", "?")
    raise LLMClientError(
        f"anthropic response had no text block; stop_reason={stop_reason}"
    )


def _usage_from_response(response: Any) -> LLMUsage:
    usage = getattr(response, "usage", None)
    if usage is None:
        return LLMUsage()
    return LLMUsage(
        input_tokens=getattr(usage, "input_tokens", 0) or 0,
        output_tokens=getattr(usage, "output_tokens", 0) or 0,
        cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
        cache_write_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
    )
