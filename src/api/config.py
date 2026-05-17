from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-driven configuration. Reads from $ENV + a `.env` file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ----- HTTP / auth ---------------------------------------------------
    api_key: str = "dev-api-key-change-me"
    """Single shared API key for the default org. Future: per-org keys."""

    cors_origins: str = "http://localhost:3000"
    """Comma-separated list of allowed origins for CORS."""

    # ----- Database ------------------------------------------------------
    database_url: str = (
        "postgresql+psycopg://cirepair:cirepair_dev@localhost:5433/cirepair"
    )
    auto_create_schema: bool = False
    """If True, call `Base.metadata.create_all` at startup. Convenient for
    dev; in production use a migration tool instead."""

    # ----- Default organization (bootstrap) ------------------------------
    default_org_name: str = "default"
    """Name of the single org created on first startup. All resources belong
    to it until per-org auth lands."""

    # ----- Pipeline ------------------------------------------------------
    anthropic_api_key: str | None = None
    openai_api_key: str | None = None
    """Required only when any agent's `*_model_id` selects an `openai/*`
    provider. Anthropic-only setups can leave this unset."""
    github_token: str | None = None
    max_attempts: int = 3

    # ----- Per-agent model selection (Phase 15) --------------------------
    # Format: `<provider>/<model>`. Same convention LiteLLM uses, e.g.:
    #   anthropic/claude-opus-4-7
    #   openai/gpt-4o
    #   openai/o3-mini
    # The pipeline factory resolves each id via `llm.make_client` at
    # construction time; changing these requires an API restart.
    debugger_model_id: str = "anthropic/claude-opus-4-7"
    planner_model_id: str = "anthropic/claude-opus-4-7"
    code_writer_model_id: str = "anthropic/claude-opus-4-7"
    auditor_model_id: str = "anthropic/claude-opus-4-7"
    documentation_model_id: str = "anthropic/claude-opus-4-7"

    # ----- GitHub webhooks -----------------------------------------------
    github_webhook_secret: str = ""
    """Shared secret configured on the GitHub repo/org webhook. Webhook
    deliveries are signed with HMAC-SHA256(secret, raw_body) in the
    `X-Hub-Signature-256` header. Empty value disables verification —
    development only; production must set this."""

    app_public_url: str = "http://localhost:8000"
    """Where this API is reachable externally — surfaced in the UI so the
    user knows what URL to configure in the GitHub webhook settings."""

    # ----- GitHub App auth (Phase 11) ------------------------------------
    github_app_id: str = ""
    """Numeric GitHub App ID. When set together with a private key, the
    auto-trigger path uses installation tokens scoped to the webhook's
    installation.id instead of the static GITHUB_TOKEN PAT."""

    github_app_private_key: str = ""
    """RSA private key (PEM contents) for the GitHub App. Multi-line env
    var — keep the BEGIN/END lines and newlines intact. Mutually exclusive
    with `github_app_private_key_path`."""

    github_app_private_key_path: str = ""
    """Path to the .pem private key file. Easier than inline PEM when you
    can mount a file into the container."""

    # ----- Background task queue (Celery, Phase 12) ----------------------
    celery_broker_url: str = ""
    """URL for the Celery broker (typically `redis://localhost:6379/0`).
    Empty value disables Celery — the dispatcher falls back to spawning a
    thread per run, which is fine for local dev / single-process setups
    but loses durability and concurrency control."""

    celery_result_backend: str = ""
    """Where Celery stores task results. Defaults to `celery_broker_url`
    when empty so a single Redis instance covers both roles. Results are
    largely cosmetic for us — we read run status from Postgres, not
    from Celery — but enabling the backend gives `inspect` visibility."""

    # ----- Observability (Langfuse, Phase 9) ----------------------------
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"
    """Set both keys (from a Langfuse project) to enable LLM tracing.
    Empty keys = inert no-op; the pipeline runs identically without
    observability data being emitted."""

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
