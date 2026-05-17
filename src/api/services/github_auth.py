"""GitHub credential resolution — single source of truth.

Two callers need a Bearer token to talk to GitHub:

  1. `auto_trigger` — fetches workflow-run logs after a webhook
  2. `default_workspace_factory` — clones the repo into the agent workspace

Both should follow the same precedence: app-installation token (per webhook
delivery) → PAT fallback (single-tenant operator setup) → None. This module
owns that logic so neither caller diverges.

The singleton `GitHubAppAuth` lives here too — same token cache shared
across log fetches and workspace clones, so we don't burn the rate limit
on duplicate token exchanges.
"""
from __future__ import annotations

import logging
import threading

from api.config import Settings
from github_integration.app_auth import (
    AppConfig,
    GitHubAppAuth,
    GitHubAppAuthError,
)

log = logging.getLogger(__name__)


# ----- singleton --------------------------------------------------------


_singleton: GitHubAppAuth | None = None
_lock = threading.Lock()


def default_app_auth(settings: Settings) -> GitHubAppAuth | None:
    """Process-wide singleton, built lazily from settings.

    Returns None when no GitHub App is configured — callers treat that as
    the signal to use the PAT path.
    """
    global _singleton
    with _lock:
        if _singleton is not None:
            return _singleton
        try:
            config = AppConfig.from_settings(
                app_id=settings.github_app_id,
                private_key=settings.github_app_private_key,
                private_key_path=settings.github_app_private_key_path,
            )
        except GitHubAppAuthError:
            log.exception("github_auth: invalid GitHub App configuration")
            return None
        if config is None:
            return None
        _singleton = GitHubAppAuth(config=config)
        log.info(
            "github_auth: GitHub App auth enabled for app_id=%d", config.app_id
        )
        return _singleton


def reset_singleton() -> None:
    """Test-only: drop the cached GitHubAppAuth so a new test can install
    a fresh fake."""
    global _singleton
    with _lock:
        _singleton = None


# ----- public helper ----------------------------------------------------


def resolve_github_token(
    settings: Settings,
    *,
    installation_id: int | None,
) -> str | None:
    """Pick a Bearer credential for the given installation context.

    Priority:
      1. App-installation token, when both an App is configured AND we
         have an installation_id (from the webhook payload or stored on
         the Run).
      2. PAT (`GITHUB_TOKEN`) — fallback for single-tenant operator setups.
      3. None — no auth configured; caller surfaces the error.

    A `GitHubAppAuthError` during installation-token exchange does NOT
    silently fall back to the PAT. That masks misconfiguration; we'd
    rather surface a clear "no token" path so the operator notices.
    """
    if installation_id is not None:
        app_auth = default_app_auth(settings)
        if app_auth is not None:
            try:
                return app_auth.installation_token(installation_id)
            except GitHubAppAuthError:
                log.exception(
                    "github_auth: installation-token exchange failed for "
                    "installation=%d; NOT falling back to PAT",
                    installation_id,
                )
                return None
    return settings.github_token or None
