"""Observability hooks for the repair pipeline.

Optional by design — when Langfuse keys aren't configured (or the package
isn't installed), `is_active()` returns False and every other entry point
short-circuits to a pass-through no-op.

`wrap_llm` is the current entry point; it operates on the
provider-agnostic `LLMClient` abstraction. `wrap_anthropic` is the
historical SDK-level wrapper, retained for callers that still pass a
raw `anthropic.Anthropic` instance.
"""
from observability.anthropic_wrap import wrap_anthropic
from observability.llm_wrap import wrap_llm
from observability.runtime import (
    RunTraceMetadata,
    flush,
    init,
    is_active,
    run_trace,
)

__all__ = [
    "RunTraceMetadata",
    "flush",
    "init",
    "is_active",
    "run_trace",
    "wrap_anthropic",
    "wrap_llm",
]
