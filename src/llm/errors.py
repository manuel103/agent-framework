"""Exceptions raised by LLM client implementations.

Agents catch the generic `LLMClientError`; specific subclasses exist for
the rare cases where the caller wants to react differently (rate limits
deserve backoff; auth errors don't).
"""
from __future__ import annotations


class LLMClientError(RuntimeError):
    """Anything that prevents a completion from succeeding.

    Wraps provider-specific exceptions so agent code doesn't need to know
    whether the underlying SDK threw `anthropic.APIError` or
    `openai.APIError`.
    """


class LLMAuthError(LLMClientError):
    """Authentication / API key failure."""


class LLMRateLimitError(LLMClientError):
    """Provider returned 429 or its equivalent."""
