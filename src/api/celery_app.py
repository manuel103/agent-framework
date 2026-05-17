"""Celery app — process-wide singleton.

Built lazily so that importing this module doesn't require Redis to be
running. The app is constructed once on first access and reused for every
`.delay()` call. Workers (`celery -A api.celery_app worker`) and the API
process resolve to the same configured app via this import.

When `CELERY_BROKER_URL` is empty, we still build a Celery instance (with
an in-memory broker that never gets used) so the `@shared_task`
decorators in `api.tasks` can register cleanly. The `dispatch_run_repair`
helper in `api.tasks` is what actually gates between Celery and
threading — call sites should use that, not `.delay()` directly.
"""
from __future__ import annotations

from celery import Celery

from api.config import get_settings


def _build_celery() -> Celery:
    settings = get_settings()
    broker = settings.celery_broker_url or "memory://"
    backend = (
        settings.celery_result_backend
        or settings.celery_broker_url
        or "cache+memory://"
    )
    app = Celery("ci_repair", broker=broker, backend=backend)
    app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
        task_track_started=True,
        # Acknowledge late: only after the task returns. If a worker dies
        # mid-pipeline, the broker re-delivers to another worker. Combined
        # with our dedupe in auto_trigger this is safe at-least-once.
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        # Pipelines run for minutes. Default visibility timeout is 1h
        # which is fine, but be explicit.
        broker_transport_options={"visibility_timeout": 3600},
    )
    # Import side-effect: ensure tasks are registered against this app
    # before any worker boots.
    import api.tasks  # noqa: F401

    return app


celery_app = _build_celery()
