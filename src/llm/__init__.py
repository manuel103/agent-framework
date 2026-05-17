"""Provider-agnostic LLM client abstraction.

Every agent (`DebuggerAgent`, `PlannerAgent`, `CodeWriterAgent`,
`SecurityAuditorAgent`, `DocumentationAgent`) depends on the `LLMClient`
protocol — not on `anthropic.Anthropic` or `openai.OpenAI` directly.
Provider choice happens at construction time via `make_client(model_id)`.

`model_id` follows the convention `<provider>/<model>`, e.g.:
    anthropic/claude-opus-4-7
    openai/gpt-4o

Anthropic-specific features (prompt caching, adaptive thinking) are
preserved transparently when on Anthropic and silently dropped when on
another provider. Schema-constrained JSON output is supported on both —
Anthropic via `output_config.format.json_schema`, OpenAI via
`response_format.json_schema`.
"""
from llm.client import LLMClient
from llm.errors import LLMClientError
from llm.factory import make_client
from llm.models import LLMCompletion, LLMUsage

__all__ = [
    "LLMClient",
    "LLMClientError",
    "LLMCompletion",
    "LLMUsage",
    "make_client",
]
