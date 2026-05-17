"""Helpers shared by the specialized agents.

Keeps the per-agent files focused on prompt + schema + parsing.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from ci_repair.models import TokenUsage
from llm.models import LLMUsage

log = logging.getLogger(__name__)

# Defaults retained for callers that still construct agents without
# passing a client (mostly tests). The factory in `tasks.py` is the
# preferred path for production.
DEFAULT_EFFORT = "high"


class StructuredOutputError(RuntimeError):
    pass


def record_usage(sink: TokenUsage | None, usage: LLMUsage) -> None:
    """Accumulate normalized LLM usage into a TokenUsage sink.

    The agents now receive `LLMCompletion` from the `LLMClient` protocol;
    `record_usage` takes the already-normalized `LLMUsage` value from
    that completion (no more reaching into Anthropic-specific response
    shapes).
    """
    if sink is None:
        return
    sink.input_tokens += usage.input_tokens
    sink.output_tokens += usage.output_tokens
    sink.cache_creation_input_tokens += usage.cache_write_tokens
    sink.cache_read_input_tokens += usage.cache_read_tokens


def parse_json_text(text: str, *, agent_name: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise StructuredOutputError(
            f"{agent_name} returned non-JSON output: {text[:500]}"
        ) from exc
    if not isinstance(data, dict):
        raise StructuredOutputError(
            f"{agent_name} returned non-object JSON: {type(data).__name__}"
        )
    return data


def truncate_for_prompt(content: str, max_chars: int) -> tuple[str, bool]:
    """Truncate file content for inclusion in a prompt. Returns (text, was_truncated)."""
    if len(content) <= max_chars:
        return content, False
    return content[:max_chars] + f"\n\n... [truncated at {max_chars} chars]", True
