"""Persist a PipelineResult into the runs/run_steps tables.

The pipeline runs to completion and returns a `PipelineResult`. We unpack
it into:
  - run row updates (final status, diagnosis, patch summary, diff, tokens)
  - one RunStep per attempt × {debug, patch, validate}
  - one RunStep each for audit + doc when present

Live per-step persistence is a future enhancement — it would require a
progress callback in the orchestrator's executors.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from api.models import Run, RunStatus, RunStep, StepName, StepStatus
from ci_repair.models import RepairStatus
from orchestrator.models import PipelineResult, ValidatedAttempt

log = logging.getLogger(__name__)


_STATUS_MAP: dict[RepairStatus, RunStatus] = {
    RepairStatus.SUCCESS: RunStatus.SUCCESS,
    RepairStatus.FAILED: RunStatus.FAILED,
    RepairStatus.ERROR: RunStatus.ERROR,
    RepairStatus.MAX_ITERATIONS_REACHED: RunStatus.MAX_ITERATIONS_REACHED,
}


def mark_run_running(db: Session, run: Run) -> None:
    run.status = RunStatus.RUNNING.value
    run.started_at = datetime.now(UTC)
    db.commit()


def mark_run_failed_with_exception(db: Session, run: Run, exc: Exception) -> None:
    run.status = RunStatus.ERROR.value
    run.error = f"{type(exc).__name__}: {exc}"
    run.completed_at = datetime.now(UTC)
    db.commit()


def persist_pipeline_result(db: Session, run: Run, result: PipelineResult) -> None:
    """Update the run row and create per-step records."""
    run.status = _STATUS_MAP.get(result.status, RunStatus.ERROR).value
    run.attempt_count = result.attempt_count
    run.tokens_input = result.usage.input_tokens
    run.tokens_output = result.usage.output_tokens
    run.tokens_cache_read = result.usage.cache_read_input_tokens
    run.tokens_cache_write = result.usage.cache_creation_input_tokens

    if result.diagnosis:
        run.final_diagnosis = result.diagnosis.root_cause_hypothesis
    if result.patch:
        run.final_fix_summary = result.patch.summary
    run.final_diff = result.final_diff
    run.error = result.error
    run.completed_at = result.completed_at or datetime.now(UTC)

    if result.audit:
        run.audit_approved = result.audit.approved
        run.audit_risks_json = [risk.model_dump() for risk in result.audit.risks]
    if result.documentation:
        run.documentation_json = result.documentation.model_dump()

    # Update the head_sha if we learned it from the pipeline (it's set when
    # the workspace clones — but we don't currently propagate that through).
    # Keeping the column nullable handles both cases.

    _create_step_records(db, run, result)
    db.commit()


def _create_step_records(db: Session, run: Run, result: PipelineResult) -> None:
    """Translate the PipelineResult into ordered RunStep rows."""
    if run.steps:
        # Idempotency: clear existing steps so re-persisting a run replaces
        # rather than appends. Useful for retries.
        for step in list(run.steps):
            db.delete(step)
        db.flush()

    seq = 0
    completed = result.completed_at or datetime.now(UTC)

    # IndexExecutor doesn't surface in PipelineResult — we record it as a
    # synthetic "success" step so the trace is self-describing.
    seq += 1
    db.add(
        RunStep(
            run_id=run.id,
            sequence=seq,
            step_name=StepName.INDEX.value,
            status=StepStatus.SUCCESS.value,
            started_at=run.started_at,
            completed_at=run.started_at,
        )
    )

    for attempt in result.attempts:
        seq = _add_attempt_steps(db, run, attempt, seq)

    if result.audit is not None:
        seq += 1
        db.add(
            RunStep(
                run_id=run.id,
                sequence=seq,
                step_name=StepName.AUDIT.value,
                status=StepStatus.SUCCESS.value,
                output_json=result.audit.model_dump(),
                completed_at=completed,
            )
        )

    if result.documentation is not None:
        seq += 1
        db.add(
            RunStep(
                run_id=run.id,
                sequence=seq,
                step_name=StepName.DOC.value,
                status=StepStatus.SUCCESS.value,
                output_json=result.documentation.model_dump(),
                completed_at=completed,
            )
        )


def _add_attempt_steps(
    db: Session, run: Run, attempt: ValidatedAttempt, seq: int
) -> int:
    """Add debug/patch/validate steps for one attempt. Returns next sequence."""
    n = attempt.attempt_number

    seq += 1
    db.add(
        RunStep(
            run_id=run.id,
            sequence=seq,
            step_name=StepName.DEBUG.value,
            attempt_number=n,
            status=StepStatus.SUCCESS.value,
            output_json=attempt.diagnosis.model_dump(),
        )
    )
    seq += 1
    db.add(
        RunStep(
            run_id=run.id,
            sequence=seq,
            step_name=StepName.PATCH.value,
            attempt_number=n,
            status=StepStatus.SUCCESS.value,
            output_json=attempt.patch.model_dump(),
        )
    )
    seq += 1
    db.add(
        RunStep(
            run_id=run.id,
            sequence=seq,
            step_name=StepName.VALIDATE.value,
            attempt_number=n,
            status=(
                StepStatus.SUCCESS.value if attempt.passed else StepStatus.FAILED.value
            ),
            output_json={
                "passed": attempt.passed,
                "exit_code": attempt.exit_code,
                "stdout": _trim(attempt.stdout),
                "stderr": _trim(attempt.stderr),
                "duration_ms": attempt.duration_ms,
            },
        )
    )
    return seq


def _trim(s: str, *, limit: int = 8_000) -> str:
    """Cap each captured output stream so a noisy run doesn't blow up the
    JSON column. Frontends can request the diff/log separately if needed.
    """
    if len(s) <= limit:
        return s
    return s[-limit:] + f"\n... [truncated; full length {len(s)} bytes]"


def update_pr(
    db: Session,
    run: Run,
    *,
    pr_url: str,
    pr_number: int,
) -> None:
    run.pr_url = pr_url
    run.pr_number = pr_number
    db.commit()


def run_to_summary_dict(run: Run) -> dict[str, Any]:
    """For debugging/logging — flat dict of the run's salient fields."""
    return {
        "id": run.id,
        "status": run.status,
        "attempts": run.attempt_count,
        "pr": run.pr_number,
        "tokens_in": run.tokens_input,
        "tokens_out": run.tokens_output,
    }
