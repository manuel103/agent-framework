"""SQLAlchemy engine + session factory.

Sync everything — FastAPI runs sync endpoints in a thread pool, which is
plenty for the throughput we need. The background task module reuses the
same engine.
"""
from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from api.config import get_settings


class Base(DeclarativeBase):
    """Base class for all ORM models."""


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def init_engine(database_url: str | None = None) -> Engine:
    """Initialize (or replace) the process-wide engine.

    Tests call this with `sqlite:///:memory:` before importing routers.
    """
    # Side-effect import: ensures all ORM models are registered against
    # Base.metadata before any caller calls `Base.metadata.create_all(...)`.
    # Without this, tests that hit init_engine before any router transitively
    # imports api.models would create an empty schema.
    from api import models  # noqa: F401

    global _engine, _session_factory
    url = database_url or get_settings().database_url
    connect_args = {}
    if url.startswith("sqlite"):
        # SQLite in-memory needs same-thread access disabled for FastAPI's
        # TestClient (which runs requests in a thread pool).
        connect_args = {"check_same_thread": False}
    _engine = create_engine(
        url,
        future=True,
        connect_args=connect_args,
        # SQLite in-memory loses data when a new connection opens. StaticPool
        # makes every session share the same connection.
        **({"poolclass": _static_pool_for_sqlite_memory(url)} if _is_sqlite_memory(url) else {}),
    )
    _session_factory = sessionmaker(
        bind=_engine,
        class_=Session,
        expire_on_commit=False,
        autoflush=False,
    )
    return _engine


def get_engine() -> Engine:
    if _engine is None:
        init_engine()
    assert _engine is not None
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    if _session_factory is None:
        init_engine()
    assert _session_factory is not None
    return _session_factory


def get_db() -> Iterator[Session]:
    """FastAPI dependency. Yields a session, closes it on request end."""
    factory = get_session_factory()
    db = factory()
    try:
        yield db
    finally:
        db.close()


def session_scope() -> Session:
    """Open a new session for code outside of a request (background tasks).

    Caller is responsible for commit/rollback and close.
    """
    return get_session_factory()()


# ----- helpers ----------------------------------------------------------


def _is_sqlite_memory(url: str) -> bool:
    return url.startswith("sqlite") and (":memory:" in url or url.endswith("://"))


def _static_pool_for_sqlite_memory(url: str):  # noqa: ARG001
    from sqlalchemy.pool import StaticPool

    return StaticPool
