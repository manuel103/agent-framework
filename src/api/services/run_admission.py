"""Per-project admission control — concurrency + monthly token budget.

Called from both the manual `POST /runs` endpoint and the webhook
auto-trigger before either creates a Run row. Two independent checks:

  1. **Concurrency**: count queued+running runs for the project; refuse
     when at `max_concurrent_runs`. Protects against a hot repo
     fan-out (many webhooks at once) overwhelming workers or Anthropic.

  2. **Monthly token budget**: sum input+output tokens consumed since
     the start of the current UTC month; refuse when at or over
     `monthly_token_budget`. Protects against a flaky test that keeps
     re-failing and racking up cost.

Both caps default to `None` on the Project (unlimited) so existing
projects keep behaving exactly as before.

The check is best-effort: a concurrent dispatch race could let one
extra run through before the count catches up. That's acceptable —
the cap is a safety net, not a hard mutex. Postgres `SELECT FOR UPDATE`
on the project row would close the race at the cost of complexity, and
nothing here justifies that yet.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.models import Project, Run, RunStatus


@dataclass
class AdmissionDecision:
    admitted: bool
    reason: str | None = None
    """Human-readable explanation when admitted=False. Surfaced verbatim
    to manual API callers and webhook `TriggerOutcome.reason`."""


_IN_FLIGHT_STATUSES = (RunStatus.QUEUED.value, RunStatus.RUNNING.value)


def check_admission(db: Session, project: Project) -> AdmissionDecision:
    if project.max_concurrent_runs is not None:
        in_flight = db.execute(
            select(func.count(Run.id)).where(
                Run.project_id == project.id,
                Run.status.in_(_IN_FLIGHT_STATUSES),
            )
        ).scalar_one()
        if in_flight >= project.max_concurrent_runs:
            return AdmissionDecision(
                admitted=False,
                reason=(
                    f"concurrency cap reached: {in_flight} in-flight "
                    f">= max_concurrent_runs={project.max_concurrent_runs}"
                ),
            )

    if project.monthly_token_budget is not None:
        month_start = datetime.now(UTC).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        used = db.execute(
            select(
                func.coalesce(
                    func.sum(Run.tokens_input + Run.tokens_output), 0
                )
            ).where(
                Run.project_id == project.id,
                Run.created_at >= month_start,
            )
        ).scalar_one()
        if used >= project.monthly_token_budget:
            return AdmissionDecision(
                admitted=False,
                reason=(
                    f"monthly token budget exhausted: {used:,} used "
                    f">= monthly_token_budget={project.monthly_token_budget:,}"
                ),
            )

    return AdmissionDecision(admitted=True)
