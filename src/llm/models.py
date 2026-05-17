"""Normalized request/response shapes for the LLM adapter layer.

Every provider (`anthropic`, `openai`, ...) maps its native types into
these. Agents only ever see normalized shapes.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LLMUsage:
    """Token accounting, normalized across providers.

    `cache_*` fields are 0 for providers without prompt caching. Anthropic
    reports both create and read; OpenAI reports a single `cached_tokens`
    that we map into `cache_read_tokens`.
    """

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass(frozen=True)
class LLMCompletion:
    """Final response from a completion call.

    `text` is the model's raw text output (expected to be JSON when the
    caller passed a `json_schema`, but it's the agent's responsibility to
    parse — providers return JSON-as-string).

    `raw` lets observability layers reach for provider-specific fields
    (stop reason, content blocks, thinking output) without forcing every
    LLMClient impl to surface them in the protocol.
    """

    text: str
    usage: LLMUsage
    model: str
    raw: object | None = None
