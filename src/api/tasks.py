"""Background task: run the Phase 5 pipeline for a queued Run.

Written as a pure function so it can be invoked from FastAPI's
BackgroundTasks today and swapped to Celery later without touching call
sites. The pipeline factory and workspace factory are injectable so tests
can substitute fakes.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any, Protocol

from celery import shared_task

from api.config import Settings, get_settings
from api.db import session_scope
from api.models import Run, RunStatus, RunType
from api.persistence import (
    mark_run_failed_with_exception,
    mark_run_running,
    persist_pipeline_result,
)
from api.services.github_auth import resolve_github_token
from ci_agents import (
    CodeWriterAgent,
    DebuggerAgent,
    DocumentationAgent,
    PlannerAgent,
    SecurityAuditorAgent,
)
from llm import LLMClient, make_client
from observability import (
    RunTraceMetadata,
    run_trace,
    wrap_llm,
)
from orchestrator.feature_pipeline import FeatureImplementationPipeline
from orchestrator.models import PipelineResult
from orchestrator.pipeline import CIRepairPipeline
from workspace_runtime import WorkspaceRuntime

log = logging.getLogger(__name__)


class _CIRepairPipelineProtocol(Protocol):
    def run_sync(
        self, workspace, *, ci_log: str, test_command: str, user_task: str | None
    ) -> PipelineResult: ...


class _FeaturePipelineProtocol(Protocol):
    def run_sync(
        self,
        workspace,
        *,
        feature_spec: str,
        test_command: str,
        user_task: str | None,
    ) -> PipelineResult: ...


PipelineFactory = Callable[..., _CIRepairPipelineProtocol]
"""Called as `factory(settings, client=wrapped_anthropic_client_or_None)`.
Test stubs should accept `**kwargs` so they tolerate the `client` arg."""

FeaturePipelineFactory = Callable[..., _FeaturePipelineProtocol]
"""Same shape as PipelineFactory but returns a FeatureImplementationPipeline-
compatible object that takes `feature_spec` instead of `ci_log`."""

WorkspaceFactory = Callable[[Run, Settings], object]
"""Returns an object with `run_command`/`read_file`/`write_file`/`destroy`/`get_diff`.
In production this is a real WorkspaceHandle; tests inject a stub."""


def _build_agent_client(
    settings: Settings,
    model_id: str,
    *,
    observability: bool,
) -> LLMClient:
    """Resolve a model_id to an LLMClient, optionally wrapped for tracing.

    `observability=True` wraps the client only when Langfuse is actually
    configured — `wrap_llm` short-circuits otherwise.
    """
    client = make_client(model_id, settings)
    return wrap_llm(client) if observability else client


def default_pipeline_factory(
    settings: Settings, *, client: Any | None = None  # noqa: ARG001 — kept for backwards-compat signature
) -> _CIRepairPipelineProtocol:
    """Build the CI repair pipeline. Each agent gets its own LLMClient,
    resolved from its per-agent `*_model_id` setting — so the debugger
    can run on `anthropic/claude-opus-4-7` while the documenter runs on
    `openai/gpt-4o`, all in the same pipeline.

    The legacy `client=` parameter is ignored (kept so existing test stubs
    that pass `client=fake` don't break — they should migrate to building
    agents directly).
    """
    return CIRepairPipeline(
        debugger=DebuggerAgent(
            client=_build_agent_client(
                settings, settings.debugger_model_id, observability=True
            ),
        ),
        code_writer=CodeWriterAgent(
            client=_build_agent_client(
                settings, settings.code_writer_model_id, observability=True
            ),
        ),
        auditor=SecurityAuditorAgent(
            client=_build_agent_client(
                settings, settings.auditor_model_id, observability=True
            ),
        ),
        documentation=DocumentationAgent(
            client=_build_agent_client(
                settings, settings.documentation_model_id, observability=True
            ),
        ),
        max_attempts=settings.max_attempts,
    )


def default_feature_pipeline_factory(
    settings: Settings, *, client: Any | None = None  # noqa: ARG001
) -> _FeaturePipelineProtocol:
    """Build the feature-implementation pipeline. Same per-agent model
    plumbing as the CI repair factory — the planner uses
    `planner_model_id`, everyone else uses their respective `*_model_id`.
    """
    return FeatureImplementationPipeline(
        planner=PlannerAgent(
            client=_build_agent_client(
                settings, settings.planner_model_id, observability=True
            ),
        ),
        code_writer=CodeWriterAgent(
            client=_build_agent_client(
                settings, settings.code_writer_model_id, observability=True
            ),
        ),
        auditor=SecurityAuditorAgent(
            client=_build_agent_client(
                settings, settings.auditor_model_id, observability=True
            ),
        ),
        documentation=DocumentationAgent(
            client=_build_agent_client(
                settings, settings.documentation_model_id, observability=True
            ),
        ),
        max_attempts=settings.max_attempts,
    )


def default_workspace_factory(run: Run, settings: Settings) -> object:
    # Mint a fresh installation token if this Run came from a webhook with
    # an installation_id. Falls back to the PAT for manually-triggered runs
    # or when the GitHub App isn't configured.
    token = resolve_github_token(
        settings, installation_id=run.github_installation_id
    )
    runtime = WorkspaceRuntime()
    return runtime.create_workspace(
        repo_url=run.project.repo_url,
        branch=run.head_branch,
        git_token=token,
    )


def run_repair_pipeline(
    run_id: str,
    *,
    settings: Settings | None = None,
    pipeline_factory: PipelineFactory | None = None,
    feature_pipeline_factory: FeaturePipelineFactory | None = None,
    workspace_factory: WorkspaceFactory | None = None,
) -> None:
    """Sync entry point. Runs the pipeline for the given run_id and persists
    every step's result. Safe to call from any sync context — owns its DB
    session and workspace lifecycle.

    Branches on `Run.run_type`: "ci_repair" → `pipeline_factory`,
    "feature_implementation" → `feature_pipeline_factory`. Tests inject
    whichever side they exercise.
    """
    settings = settings or get_settings()
    pipeline_factory = pipeline_factory or default_pipeline_factory
    feature_pipeline_factory = (
        feature_pipeline_factory or default_feature_pipeline_factory
    )
    workspace_factory = workspace_factory or default_workspace_factory

    log.info("task: starting run_id=%s", run_id)
    with session_scope() as db:
        run = db.get(Run, run_id)
        if run is None:
            log.error("task: run_id=%s not found", run_id)
            return
        if run.status != RunStatus.QUEUED.value:
            log.warning(
                "task: run_id=%s is %s (expected queued), skipping",
                run_id,
                run.status,
            )
            return

        mark_run_running(db, run)
        # Snapshot the values we need outside the workspace block so we
        # don't accidentally use a stale ORM instance after destroy().
        run_type = run.run_type
        ci_log = run.ci_log
        feature_spec = run.feature_spec
        test_command = run.test_command
        user_task = run.user_task
        trace_meta = RunTraceMetadata(
            run_id=run.id,
            project_name=run.project.name,
            repo_full_name=run.project.github_full_name,
            head_branch=run.head_branch,
            github_run_id=run.github_run_id,
            user_task=user_task,
        )

        workspace = None
        try:
            workspace = workspace_factory(run, settings)
            with run_trace(trace_meta):
                # Each agent now builds its own LLMClient from settings
                # — observability wrapping happens inside the pipeline
                # factory, so the trace scope established here picks up
                # every per-agent call regardless of provider.
                if run_type == RunType.FEATURE_IMPLEMENTATION.value:
                    feature_pipeline = feature_pipeline_factory(settings)
                    result = feature_pipeline.run_sync(
                        workspace,
                        feature_spec=feature_spec or "",
                        test_command=test_command,
                        user_task=user_task,
                    )
                else:
                    pipeline = pipeline_factory(settings)
                    result = pipeline.run_sync(
                        workspace,
                        ci_log=ci_log or "",
                        test_command=test_command,
                        user_task=user_task,
                    )
            persist_pipeline_result(db, run, result)
            log.info(
                "task: run_id=%s finished status=%s attempts=%d",
                run_id,
                run.status,
                run.attempt_count,
            )
        except Exception as exc:  # noqa: BLE001
            log.exception("task: run_id=%s failed", run_id)
            mark_run_failed_with_exception(db, run, exc)
        finally:
            if workspace is not None and hasattr(workspace, "destroy"):
                try:
                    workspace.destroy()
                except Exception:  # noqa: BLE001
                    log.exception("task: failed to destroy workspace for run %s", run_id)


# ----- Celery wrapper + dispatcher --------------------------------------


@shared_task(name="api.run_repair_pipeline", ignore_result=True)
def run_repair_pipeline_task(run_id: str) -> None:
    """Thin Celery wrapper around `run_repair_pipeline`.

    Kept narrow so the underlying function stays test-friendly (pure sync,
    injectable factories) — only this wrapper carries Celery-specific
    semantics like ack-late and retries.
    """
    run_repair_pipeline(run_id)


def dispatch_run_repair(run_id: str, *, settings: Settings | None = None) -> None:
    """Enqueue a run for the worker — or, in dev, spawn a thread.

    Single entry point used by both the manual `POST /runs` endpoint and
    the webhook auto-trigger. Routes to Celery when a broker is
    configured; falls back to `threading.Thread` so local dev without
    Redis still works end-to-end.

    Returns immediately in both modes — callers must not block on this.
    """
    settings = settings or get_settings()
    if settings.celery_broker_url:
        run_repair_pipeline_task.delay(run_id)
        return
    threading.Thread(
        target=run_repair_pipeline,
        args=(run_id,),
        daemon=True,
        name=f"pipeline-{run_id[:8]}",
    ).start()
