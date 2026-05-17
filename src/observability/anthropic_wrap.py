"""Wrap an Anthropic client to emit Langfuse generations.

Intercepts `.messages.create()` and `.messages.stream()` — the two methods
the agents use. When observability isn't active, returns the client
unchanged (zero overhead).

The wrapper duck-types the `anthropic.Anthropic` surface for the calls we
actually use; we never reach into the SDK's private state.
"""
from __future__ import annotations

import logging
import time
from typing import Any

from observability.runtime import current_trace, is_active

log = logging.getLogger(__name__)

# Cap the size of the input/output bodies we send to Langfuse. Diagnoses
# and patches can be enormous; we don't want to bloat trace storage or hit
# Langfuse's payload limits.
_MAX_FIELD_CHARS = 100_000


def wrap_anthropic(client: Any) -> Any:
    """If observability is active, return a proxy that logs every LLM call
    as a generation. Otherwise return the client unchanged."""
    if not is_active():
        return client
    return _AnthropicProxy(client)


# ----- proxies -----------------------------------------------------------


class _AnthropicProxy:
    """Thin wrapper exposing the `.messages` namespace and falling through
    for anything else (which we don't use)."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    @property
    def messages(self) -> _MessagesProxy:
        return _MessagesProxy(self._inner.messages)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class _MessagesProxy:
    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def create(self, **kwargs: Any) -> Any:
        trace = current_trace()
        if trace is None:
            return self._inner.create(**kwargs)

        generation = _start_generation(trace, kwargs, name=_infer_name(kwargs))
        started = time.monotonic()
        try:
            response = self._inner.create(**kwargs)
        except Exception as exc:  # noqa: BLE001
            _end_generation_error(generation, exc, started)
            raise
        _end_generation_success(generation, response, started)
        return response

    def stream(self, **kwargs: Any) -> Any:
        trace = current_trace()
        if trace is None:
            return self._inner.stream(**kwargs)
        return _StreamProxy(self._inner.stream(**kwargs), trace, kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class _StreamProxy:
    """Wraps the context manager returned by `messages.stream(...)`.

    Logs the generation when `get_final_message()` is called — that's the
    point at which the agent has the full response and the SDK has the
    final `usage` block. Iteration over `text_stream` etc. is unaffected.
    """

    def __init__(self, inner_cm: Any, trace: Any, kwargs: dict[str, Any]) -> None:
        self._inner_cm = inner_cm
        self._trace = trace
        self._kwargs = kwargs
        self._inner_stream: Any = None
        self._generation: Any = None
        self._started: float = 0.0

    def __enter__(self) -> _StreamProxy:
        self._inner_stream = self._inner_cm.__enter__()
        self._generation = _start_generation(
            self._trace, self._kwargs, name=_infer_name(self._kwargs)
        )
        self._started = time.monotonic()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> Any:
        if exc is not None and self._generation is not None:
            _end_generation_error(self._generation, exc, self._started)
            self._generation = None
        return self._inner_cm.__exit__(exc_type, exc, tb)

    def get_final_message(self) -> Any:
        response = self._inner_stream.get_final_message()
        if self._generation is not None:
            _end_generation_success(self._generation, response, self._started)
            # Don't end twice on __exit__
            self._generation = None
        return response

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner_stream, name)


# ----- helpers -----------------------------------------------------------


def _start_generation(trace: Any, kwargs: dict[str, Any], *, name: str) -> Any | None:
    try:
        return trace.generation(
            name=name,
            model=kwargs.get("model"),
            input=_truncate(_serialize_messages(kwargs.get("messages"))),
            model_parameters={
                k: kwargs[k]
                for k in ("max_tokens", "thinking", "output_config")
                if k in kwargs
            },
        )
    except Exception:  # noqa: BLE001
        log.exception("observability: failed to start generation; continuing")
        return None


def _end_generation_success(generation: Any, response: Any, started: float) -> None:
    if generation is None:
        return
    elapsed_ms = int((time.monotonic() - started) * 1000)
    try:
        generation.end(
            output=_truncate(_serialize_content(getattr(response, "content", None))),
            usage_details=_usage_details(response),
            metadata={
                "latency_ms": elapsed_ms,
                "stop_reason": getattr(response, "stop_reason", None),
            },
        )
    except Exception:  # noqa: BLE001
        log.exception("observability: failed to end generation")


def _end_generation_error(generation: Any, exc: BaseException, started: float) -> None:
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


def _usage_details(response: Any) -> dict[str, int]:
    usage = getattr(response, "usage", None)
    if usage is None:
        return {}
    out: dict[str, int] = {}
    for src_attr, dst_key in (
        ("input_tokens", "input"),
        ("output_tokens", "output"),
        ("cache_read_input_tokens", "cache_read_input"),
        ("cache_creation_input_tokens", "cache_creation_input"),
    ):
        value = getattr(usage, src_attr, None)
        if value is not None:
            out[dst_key] = value
    return out


def _serialize_messages(messages: Any) -> Any:
    """Make Anthropic message list JSON-safe for Langfuse storage."""
    if messages is None:
        return None
    if not isinstance(messages, list):
        return repr(messages)
    out: list[Any] = []
    for m in messages:
        if isinstance(m, dict):
            out.append(m)
        else:
            out.append(repr(m))
    return out


def _serialize_content(content: Any) -> Any:
    """Convert response.content (list of blocks) to a JSON-friendly form."""
    if content is None:
        return None
    if not isinstance(content, list):
        return repr(content)
    out: list[Any] = []
    for block in content:
        kind = getattr(block, "type", None)
        if kind == "text":
            out.append({"type": "text", "text": getattr(block, "text", "")})
        elif kind == "thinking":
            text = getattr(block, "thinking", "") or ""
            out.append({"type": "thinking", "text": text})
        elif kind == "tool_use":
            out.append(
                {
                    "type": "tool_use",
                    "name": getattr(block, "name", None),
                    "input": getattr(block, "input", None),
                }
            )
        else:
            out.append({"type": kind, "repr": repr(block)})
    return out


def _truncate(value: Any) -> Any:
    """Cap stringified payloads to a sane upper bound so traces stay light."""
    if isinstance(value, str) and len(value) > _MAX_FIELD_CHARS:
        return value[:_MAX_FIELD_CHARS] + f"\n... [truncated; full length {len(value)}]"
    return value


def _infer_name(kwargs: dict[str, Any]) -> str:
    """Best-effort name for the generation. The model + a hash of the
    first system block. Agents could attach better names via metadata
    if we wanted; for now the agent context comes from the parent trace.
    """
    model = kwargs.get("model", "anthropic")
    streaming = "stream" if "tools" in kwargs else "single"  # weak heuristic
    return f"{model}.{streaming}"
