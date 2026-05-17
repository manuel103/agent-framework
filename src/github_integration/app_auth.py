"""GitHub App authentication.

A GitHub App proves its identity by signing a short-lived JWT with an RSA
private key. That JWT is then exchanged for an installation-scoped access
token (1-hour TTL) that can be used as a Bearer credential against the
GitHub REST API.

Architecture:

  AppConfig          (immutable: app_id + PEM)
   └─> GitHubAppAuth
        ├─ _generate_jwt()                    # in-memory, no network
        ├─ _exchange_jwt(installation_id)     # one HTTP call to GitHub
        └─ installation_token(id)             # cache wrapper

Token cache is in-process. For multi-worker deployments, swap the cache
for Redis later — the public surface stays the same.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import httpx
import jwt

log = logging.getLogger(__name__)

# Safety margin: refresh a token if it has less than this many seconds left.
# Real GitHub installation tokens last 3600s; refreshing at <120s is plenty.
_REFRESH_BEFORE_EXPIRY_SECS = 120

# Max JWT lifetime allowed by GitHub is 10 minutes. We use 9 to be safe.
_JWT_TTL_SECS = 9 * 60


class GitHubAppAuthError(RuntimeError):
    """Raised when JWT generation or token exchange fails fatally."""


@dataclass(frozen=True)
class AppConfig:
    app_id: int
    private_key: str  # PEM contents

    @classmethod
    def from_settings(
        cls,
        *,
        app_id: str,
        private_key: str,
        private_key_path: str,
    ) -> AppConfig | None:
        """Build from Settings fields. Returns None when any required piece
        is missing — caller treats None as 'app auth not configured'.
        """
        if not app_id:
            return None
        try:
            numeric_id = int(app_id)
        except ValueError as exc:
            raise GitHubAppAuthError(
                f"GITHUB_APP_ID must be numeric, got {app_id!r}"
            ) from exc

        pem = private_key.strip()
        if not pem and private_key_path:
            path = Path(private_key_path).expanduser()
            if not path.is_file():
                raise GitHubAppAuthError(
                    f"GITHUB_APP_PRIVATE_KEY_PATH does not exist: {path}"
                )
            pem = path.read_text(encoding="utf-8")
        if not pem:
            return None
        if "-----BEGIN" not in pem:
            raise GitHubAppAuthError(
                "GITHUB_APP_PRIVATE_KEY does not look like a PEM "
                "(no -----BEGIN line). Check your env var quoting."
            )
        return cls(app_id=numeric_id, private_key=pem)


@dataclass
class _CachedToken:
    token: str
    expires_at: float  # unix timestamp (seconds)

    @property
    def fresh(self) -> bool:
        return self.expires_at - time.time() > _REFRESH_BEFORE_EXPIRY_SECS


@dataclass
class GitHubAppAuth:
    """Holds the app's private key + a per-installation token cache.

    Thread-safe — token exchange happens under a lock so concurrent
    BackgroundTasks for the same installation don't make redundant API
    calls. Per-installation locks avoid serializing distinct installations.
    """

    config: AppConfig
    http: httpx.Client = field(default_factory=lambda: httpx.Client(timeout=20))
    _cache: dict[int, _CachedToken] = field(default_factory=dict)
    _locks: dict[int, threading.Lock] = field(default_factory=dict)
    _global_lock: threading.Lock = field(default_factory=threading.Lock)

    def installation_token(self, installation_id: int) -> str:
        """Return a valid token for this installation. Generates a fresh
        one if the cached one is missing or close to expiry.
        """
        lock = self._lock_for(installation_id)
        with lock:
            cached = self._cache.get(installation_id)
            if cached is not None and cached.fresh:
                log.debug(
                    "app_auth: cache hit for installation=%d", installation_id
                )
                return cached.token
            log.info(
                "app_auth: exchanging JWT for installation=%d token",
                installation_id,
            )
            fresh = self._exchange_jwt(installation_id)
            self._cache[installation_id] = fresh
            return fresh.token

    def invalidate(self, installation_id: int) -> None:
        """Drop the cached token. Useful when a 401 indicates revocation."""
        lock = self._lock_for(installation_id)
        with lock:
            self._cache.pop(installation_id, None)

    # ----- internals ----------------------------------------------------

    def _lock_for(self, installation_id: int) -> threading.Lock:
        with self._global_lock:
            lock = self._locks.get(installation_id)
            if lock is None:
                lock = threading.Lock()
                self._locks[installation_id] = lock
            return lock

    def _generate_jwt(self) -> str:
        now = int(time.time())
        # Backdate `iat` by 60s to absorb clock skew between our host and GitHub
        payload = {
            "iat": now - 60,
            "exp": now + _JWT_TTL_SECS,
            "iss": str(self.config.app_id),
        }
        try:
            return jwt.encode(payload, self.config.private_key, algorithm="RS256")
        except Exception as exc:  # noqa: BLE001 — any signing failure is fatal
            raise GitHubAppAuthError(f"JWT signing failed: {exc}") from exc

    def _exchange_jwt(self, installation_id: int) -> _CachedToken:
        bearer = self._generate_jwt()
        try:
            response = self.http.post(
                f"https://api.github.com/app/installations/{installation_id}/access_tokens",
                headers={
                    "Authorization": f"Bearer {bearer}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                    "User-Agent": "autonomous-ci-repair/0.1",
                },
            )
        except httpx.RequestError as exc:
            raise GitHubAppAuthError(
                f"network error exchanging JWT: {exc}"
            ) from exc

        if response.status_code != 201:
            raise GitHubAppAuthError(
                f"installation token exchange returned "
                f"{response.status_code}: {response.text[:200]}"
            )
        body = response.json()
        token = body.get("token")
        expires_at_raw = body.get("expires_at")
        if not token or not expires_at_raw:
            raise GitHubAppAuthError(
                f"unexpected token-exchange response shape: {body!r}"
            )
        expires_at = _parse_iso8601_unix(expires_at_raw)
        return _CachedToken(token=token, expires_at=expires_at)


def _parse_iso8601_unix(value: str) -> float:
    """Parse '2026-05-16T15:00:00Z' into a unix timestamp."""
    # Python's datetime.fromisoformat handles trailing 'Z' from 3.11+ but
    # we explicitly normalize for clarity.
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
