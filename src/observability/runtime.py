"""Process-wide Langfuse client + per-Run trace context.

Architecture: one Langfuse `trace` per pipeline Run. Each LLM call inside
becomes a `generation` attached to that trace. Trace propagation is via a
`ContextVar` so the Anthropic wrapper picks up the active trace without
agents needing to thread it through.
"""
from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)

# ----- module-level state ------------------------------------------------

# The Langfuse client (None until init() configures it; stays None if the
# user didn't set keys).
_client: Any | None = None

# Active trace for the current task. Read by the Anthropic wrapper to
# attach generations. None outside a `run_trace(...)` block.
_current_trace: ContextVar[Any | None] = ContextVar(
    "observability_current_trace", default=None
)


@dataclass
class RunTraceMetadata:
    """Inputs to `run_trace(...)`. Kept as a dataclass so callers can fill
    fields they have and rely on defaults for the rest."""

    run_id: str
    project_name: str
    repo_full_name: str | None = None
    head_branch: str | None = None
    github_run_id: int | None = None
    user_task: str | None = None


# ----- lifecycle ---------------------------------------------------------


def init(
    *,
    public_key: str,
    secret_key: str,
    host: str | None = None,
) -> bool:
    """Configure the singleton Langfuse client. Returns True if active.

    Safe to call multiple times — subsequent calls with matching keys are
    no-ops; mismatched keys log a warning but don't error.
    """
    global _client
    if not public_key or not secret_key:
        log.info("observability: keys not set; tracing disabled")
        _client = None
        return False
    if _client is not None:
        return True

    try:
        from langfuse import Langfuse
    except ImportError:
        log.warning("observability: langfuse not installed; tracing disabled")
        _client = None
        return False

    try:
        _client = Langfuse(
            public_key=public_key,
            secret_key=secret_key,
            host=host or "https://cloud.langfuse.com",
        )
    except Exception as exc:  # noqa: BLE001
        log.exception("observability: Langfuse() raised; tracing disabled: %s", exc)
        _client = None
        return False
    log.info("observability: Langfuse active at %s", host)
    return True


def is_active() -> bool:
    return _client is not None


def flush() -> None:
    """Force-flush pending events. Call before shutdown."""
    if _client is None:
        return
    try:
        _client.flush()
    except Exception:  # noqa: BLE001
        log.exception("observability: flush failed")


def reset() -> None:
    """Test-only: forget the client + clear the context var."""
    global _client
    _client = None
    _current_trace.set(None)


# ----- trace context -----------------------------------------------------


@contextmanager
def run_trace(meta: RunTraceMetadata) -> Iterator[Any | None]:
    """Open a trace for one Run. Yields the trace handle (or None when
    observability isn't active). All Anthropic calls inside this block
    are auto-logged as generations under this trace.
    """
    if _client is None:
        yield None
        return

    try:
        trace = _client.trace(
            name="ci-repair-run",
            session_id=meta.run_id,
            user_id=meta.project_name,
            tags=["ci-repair", _branch_tag(meta.head_branch)],
            metadata={
                "run_id": meta.run_id,
                "repo": meta.repo_full_name,
                "branch": meta.head_branch,
                "github_run_id": meta.github_run_id,
                "user_task": meta.user_task,
            },
        )
    except Exception:  # noqa: BLE001
        log.exception("observability: trace creation failed; disabling for this run")
        yield None
        return

    token = _current_trace.set(trace)
    try:
        yield trace
    finally:
        _current_trace.reset(token)
        flush()


def current_trace() -> Any | None:
    """The active trace for this task, or None."""
    return _current_trace.get()


# ----- internals ---------------------------------------------------------


def _branch_tag(branch: str | None) -> str:
    return f"branch:{branch}" if branch else "branch:unknown"
