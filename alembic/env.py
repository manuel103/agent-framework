"""Alembic environment.

Loads our SQLAlchemy Base + DATABASE_URL from settings so `alembic upgrade
head` uses the same DB the API does. Set the URL explicitly via the
config object (`cfg.set_main_option("sqlalchemy.url", ...)`) to override
for tests.
"""
from __future__ import annotations

import os

# Make `src/` importable when running `alembic ...` from the repo root.
# alembic.ini already prepends "src" to sys.path; this is a safety belt.
import sys
from logging.config import fileConfig
from pathlib import Path

from sqlalchemy import engine_from_config, pool

from alembic import context

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC = _REPO_ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import api.models  # noqa: F401, E402  — register tables on Base.metadata
from api.db import Base  # noqa: E402

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)


def _resolve_url() -> str:
    """Pick the DB URL in this order: explicit -x url=... → env → settings."""
    x_args = context.get_x_argument(as_dictionary=True)
    if "url" in x_args:
        return x_args["url"]
    if config.get_main_option("sqlalchemy.url"):
        return config.get_main_option("sqlalchemy.url")
    if env_url := os.environ.get("DATABASE_URL"):
        return env_url
    from api.config import get_settings

    return get_settings().database_url


target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Generate SQL without connecting — useful for review."""
    context.configure(
        url=_resolve_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Apply migrations against a live database."""
    section = config.get_section(config.config_ini_section) or {}
    section["sqlalchemy.url"] = _resolve_url()

    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # SQLite doesn't support most ALTER operations natively;
            # render_as_batch wraps them so they work in tests.
            render_as_batch=connection.dialect.name == "sqlite",
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
