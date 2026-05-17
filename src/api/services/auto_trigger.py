"""Auto-trigger a Run when a GitHub workflow run fails.

Pure-ish — takes everything it needs as arguments so the webhook router
stays thin and tests can call it directly. Idempotent: a redelivered
webhook for the same `workflow_run.id` won't create a duplicate Run.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.config import Settings, get_settings
from api.db import session_scope
from api.models import Project, Run, RunStatus
from api.services.github_auth import resolve_github_token
from api.services.run_admission import check_admission
from api.tasks import dispatch_run_repair
from github_integration.ci_logs import CILogFetcher
from github_integration.client import GitHubAPIError, GitHubClient

log = logging.getLogger(__name__)


@dataclass
class TriggerOutcome:
    triggered: bool
    """True when a Run was created and the pipeline was enqueued."""
    reason: str
    """Human-readable explanation (especially when triggered=False)."""
    run_id: str | None = None


def handle_failed_workflow_run(
    repo_full_name: str,
    workflow_run: dict[str, Any],
    *,
    installation_id: int | None = None,
    settings: Settings | None = None,
    pipeline_invoker=None,
    github_client_factory=None,
) -> TriggerOutcome:
    """Inspect a completed-failed workflow_run payload and queue a repair.

    `installation_id` is the `installation.id` from the webhook payload —
    when our GitHub App is configured AND this is set, we use a per-
    installation token (preferred). Otherwise we fall back to `GITHUB_TOKEN`
    if one is set. If neither is available, we skip with a clear reason.

    The installation_id is also persisted on the Run row so the workspace
    factory can mint a fresh installation token at pipeline-start time —
    that way the agent's `git clone` also benefits from app auth.

    `pipeline_invoker` is the callable used to start the pipeline once a
    Run row exists. Defaults to `dispatch_run_repair`, which routes to
    Celery when a broker is configured and falls back to threading
    otherwise — either way this function returns fast. Tests inject a
    recorder.

    `github_client_factory(token)` lets tests inject a fake GitHubClient.
    """
    settings = settings or get_settings()
    pipeline_invoker = pipeline_invoker or _default_pipeline_invoker
    github_client_factory = github_client_factory or _default_github_client_factory

    run_id_gh = workflow_run.get("id")
    if run_id_gh is None:
        return TriggerOutcome(False, "payload missing workflow_run.id")

    head_branch = workflow_run.get("head_branch")
    head_sha = workflow_run.get("head_sha")
    if not head_branch:
        return TriggerOutcome(False, "payload missing head_branch")

    with session_scope() as db:
        project = _resolve_project(db, repo_full_name)
        if project is None:
            return TriggerOutcome(
                False, f"no project bound to {repo_full_name!r}"
            )
        if not project.auto_repair_enabled:
            return TriggerOutcome(
                False, f"auto-repair disabled for project {project.name!r}"
            )
        if not project.default_test_command:
            return TriggerOutcome(
                False,
                f"project {project.name!r} has no default_test_command",
            )

        token = resolve_github_token(
            settings, installation_id=installation_id
        )
        if token is None:
            return TriggerOutcome(
                False,
                "no GitHub auth configured (set GITHUB_APP_ID + private key, "
                "or GITHUB_TOKEN as a fallback)",
            )

        # Dedupe — webhook deliveries are at-least-once.
        existing = db.execute(
            select(Run).where(
                Run.project_id == project.id,
                Run.github_run_id == run_id_gh,
            )
        ).scalar_one_or_none()
        if existing is not None:
            return TriggerOutcome(
                False,
                f"run for workflow_run.id={run_id_gh} already exists",
                run_id=existing.id,
            )

        # Admission control — check before fetching logs so we don't burn
        # a GitHub API call (and rate-limit budget) on a project at its cap.
        decision = check_admission(db, project)
        if not decision.admitted:
            return TriggerOutcome(False, decision.reason or "not admitted")

        # Fetch logs
        owner, repo = repo_full_name.split("/", 1)
        try:
            with github_client_factory(token) as gh:
                fetcher = CILogFetcher(gh)
                _, job_logs = fetcher.fetch_failing_job_logs(
                    owner, repo, run_id_gh
                )
                if not job_logs:
                    return TriggerOutcome(
                        False,
                        f"no fetchable logs for workflow_run.id={run_id_gh}",
                    )
                ci_log = fetcher.stitch_ci_log(job_logs)
        except GitHubAPIError as exc:
            log.exception("auto_trigger: GitHub API failure")
            return TriggerOutcome(False, f"github api: {exc.message}")

        run = Run(
            project_id=project.id,
            status=RunStatus.QUEUED.value,
            head_branch=head_branch,
            head_sha=head_sha,
            test_command=project.default_test_command,
            user_task=None,
            ci_log=ci_log,
            github_run_id=run_id_gh,
            github_run_url=workflow_run.get("html_url"),
            github_installation_id=installation_id,
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        run_id = run.id

    pipeline_invoker(run_id)
    log.info(
        "auto_trigger: queued run=%s for %s workflow_run=%s installation=%s",
        run_id,
        repo_full_name,
        run_id_gh,
        installation_id,
    )
    return TriggerOutcome(True, "queued", run_id=run_id)


# ----- internals --------------------------------------------------------


def _resolve_project(db: Session, repo_full_name: str) -> Project | None:
    """Look up the project bound to this repo via `github_full_name`.

    Note: scoped within the default organization implicitly — multi-org
    routing would key on (installation_id, repo_full_name).
    """
    return db.execute(
        select(Project).where(Project.github_full_name == repo_full_name)
    ).scalar_one_or_none()


def _default_pipeline_invoker(run_id: str) -> None:
    """Default invoker. Delegates to `dispatch_run_repair`, which picks
    Celery vs threading based on `CELERY_BROKER_URL`."""
    dispatch_run_repair(run_id)


def _default_github_client_factory(token: str) -> GitHubClient:
    return GitHubClient(token=token)
