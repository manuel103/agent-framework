"""The `LLMClient` protocol — the seam every agent depends on.

Provider-specific clients implement `complete_json` by translating these
parameters into their native API. Observability proxies wrap an
`LLMClient` and intercept `complete_json` calls.
"""
from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from llm.models import LLMCompletion


@runtime_checkable
class LLMClient(Protocol):
    """Minimum surface every agent uses.

    A single method covers both modes the agents need:
      * Non-streaming: one network round-trip, return the full completion.
      * Streaming (`stream=True`): used by agents that emit large outputs
        (e.g. CodeWriter rewriting whole files). The implementation
        streams internally to avoid HTTP timeouts but returns the same
        normalized `LLMCompletion` once the stream is exhausted.

    `json_schema` is a JSON Schema (draft 2020-12 / OpenAPI 3.1 subset).
    Anthropic enforces via `output_config.format.json_schema`; OpenAI
    enforces via `response_format.json_schema` with strict=True. Both
    return the response as a JSON string in `LLMCompletion.text` — the
    agent parses with `json.loads` (or our `parse_json_text` helper).
    """

    @property
    def model(self) -> str:
        """The model identifier this client targets (e.g. 'claude-opus-4-7').
        Used by observability to label generations."""
        ...

    @property
    def provider(self) -> str:
        """One of 'anthropic', 'openai', ... Set by the factory; used by
        observability proxies to pick the right serialization."""
        ...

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
        """Run one completion. Returns a normalized `LLMCompletion`."""
        ...
