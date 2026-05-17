"""Wrap an `LLMClient` to emit Langfuse generations.

Provider-agnostic: intercepts `complete_json` calls regardless of which
provider implements them. When observability isn't active, returns the
client unchanged (zero overhead).

Replaces the old `anthropic_wrap` which was tied to the Anthropic SDK
shape. The new wrapper sits one level higher, at the `LLMClient`
abstraction, so it works for every provider with the same code.
"""
from __future__ import annotations

import logging
import time
from typing import Any

from llm.client import LLMClient
from llm.models import LLMCompletion
from observability.runtime import current_trace, is_active

log = logging.getLogger(__name__)

# Cap the size of the input/output bodies we send to Langfuse. Agent
# inputs (file dumps) and outputs (full file rewrites) can be enormous.
_MAX_FIELD_CHARS = 100_000


def wrap_llm(client: LLMClient) -> LLMClient:
    """If observability is active, return a proxy that logs every
    `complete_json` call as a generation. Otherwise return the client
    unchanged."""
    if not is_active():
        return client
    return _LLMProxy(client)


class _LLMProxy(LLMClient):
    """Provider-agnostic proxy around any `LLMClient`."""

    def __init__(self, inner: LLMClient) -> None:
        self._inner = inner

    @property
    def model(self) -> str:
        return self._inner.model

    @property
    def provider(self) -> str:
        return self._inner.provider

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
        trace = current_trace()
        if trace is None:
            return self._inner.complete_json(
                system=system,
                user=user,
                json_schema=json_schema,
                max_tokens=max_tokens,
                stream=stream,
                schema_name=schema_name,
            )

        generation = _start_generation(
            trace,
            name=f"{self._inner.provider}.{self._inner.model}",
            system=system,
            user=user,
            max_tokens=max_tokens,
            schema_name=schema_name,
            model=self._inner.model,
        )
        started = time.monotonic()
        try:
            completion = self._inner.complete_json(
                system=system,
                user=user,
                json_schema=json_schema,
                max_tokens=max_tokens,
                stream=stream,
                schema_name=schema_name,
            )
        except Exception as exc:  # noqa: BLE001
            _end_generation_error(generation, exc, started)
            raise
        _end_generation_success(generation, completion, started)
        return completion


# ----- helpers -----------------------------------------------------------


def _start_generation(
    trace: Any,
    *,
    name: str,
    system: str,
    user: str,
    max_tokens: int,
    schema_name: str,
    model: str,
) -> Any | None:
    try:
        return trace.generation(
            name=name,
            model=model,
            input=_truncate(
                {
                    "system": system,
                    "messages": [{"role": "user", "content": user}],
                }
            ),
            model_parameters={
                "max_tokens": max_tokens,
                "schema_name": schema_name,
            },
        )
    except Exception:  # noqa: BLE001
        log.exception("observability: failed to start generation; continuing")
        return None


def _end_generation_success(
    generation: Any, completion: LLMCompletion, started: float
) -> None:
    if generation is None:
        return
    elapsed_ms = int((time.monotonic() - started) * 1000)
    try:
        generation.end(
            output=_truncate(completion.text),
            usage_details={
                "input": completion.usage.input_tokens,
                "output": completion.usage.output_tokens,
                "cache_read_input": completion.usage.cache_read_tokens,
                "cache_creation_input": completion.usage.cache_write_tokens,
            },
            metadata={"latency_ms": elapsed_ms},
        )
    except Exception:  # noqa: BLE001
        log.exception("observability: failed to end generation")


def _end_generation_error(
    generation: Any, exc: BaseException, started: float
) -> None:
    if generation is None:
        return
    elapsed_ms = int((time.monotonic() - started) * 1000)
    try:
        generation.end(
            level="ERROR",
            status_message=f"{type(exc).__name__}: {exc}",
            metadata={"latency_ms": elapsed_ms},
        )
    except Exception:  # noqa: BLE001
        log.exception("observability: failed to end errored generation")


def _truncate(value: Any) -> Any:
    """Cap stringified payloads to a sane upper bound so traces stay light."""
    if isinstance(value, str) and len(value) > _MAX_FIELD_CHARS:
        return value[:_MAX_FIELD_CHARS] + f"\n... [truncated; full length {len(value)}]"
    if isinstance(value, dict):
        return {k: _truncate(v) for k, v in value.items()}
    return value
