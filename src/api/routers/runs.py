from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from api.deps import DbDep, OrgDep
from api.models import Project, Run, RunStatus
from api.schemas import (
    DiffOut,
    LogOut,
    RunCreate,
    RunListItem,
    RunOut,
    RunStepOut,
)
from api.services.run_admission import check_admission
from api.tasks import dispatch_run_repair

router = APIRouter(tags=["runs"])


@router.post(
    "/projects/{project_id}/runs",
    response_model=RunOut,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_run(
    project_id: str,
    payload: RunCreate,
    db: DbDep,
    org: OrgDep,
) -> RunOut:
    project = db.get(Project, project_id)
    if project is None or project.organization_id != org.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="project not found"
        )

    decision = check_admission(db, project)
    if not decision.admitted:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=decision.reason,
        )

    head_branch = payload.head_branch.strip() or project.default_branch
    run = Run(
        project_id=project.id,
        status=RunStatus.QUEUED.value,
        run_type=payload.run_type.value,
        head_branch=head_branch,
        test_command=payload.test_command,
        user_task=payload.user_task,
        ci_log=payload.ci_log,
        feature_spec=payload.feature_spec,
        github_run_id=payload.github_run_id,
        github_run_url=payload.github_run_url,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    dispatch_run_repair(run.id)
    return RunOut.from_orm_row(run)


@router.get("/projects/{project_id}/runs", response_model=list[RunListItem])
def list_project_runs(
    project_id: str, db: DbDep, org: OrgDep, limit: int = 50
) -> list[Run]:
    project = db.get(Project, project_id)
    if project is None or project.organization_id != org.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="project not found"
        )
    return list(
        db.execute(
            select(Run)
            .where(Run.project_id == project.id)
            .order_by(Run.created_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )


@router.get("/runs", response_model=list[RunListItem])
def list_all_runs(db: DbDep, org: OrgDep, limit: int = 50) -> list[Run]:
    """List runs across all projects in the org. Useful for the dashboard."""
    return list(
        db.execute(
            select(Run)
            .join(Project, Run.project_id == Project.id)
            .where(Project.organization_id == org.id)
            .order_by(Run.created_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )


@router.get("/runs/{run_id}", response_model=RunOut)
def get_run(run_id: str, db: DbDep, org: OrgDep) -> RunOut:
    run = _get_run_in_org(db, run_id, org.id)
    return RunOut.from_orm_row(run)


@router.get("/runs/{run_id}/steps", response_model=list[RunStepOut])
def get_run_steps(run_id: str, db: DbDep, org: OrgDep):
    run = _get_run_in_org(db, run_id, org.id)
    return run.steps  # ordered by sequence per relationship config


@router.get("/runs/{run_id}/diff", response_model=DiffOut)
def get_run_diff(run_id: str, db: DbDep, org: OrgDep) -> DiffOut:
    run = _get_run_in_org(db, run_id, org.id)
    return DiffOut(diff=run.final_diff or "")


@router.get("/runs/{run_id}/logs", response_model=LogOut)
def get_run_logs(run_id: str, db: DbDep, org: OrgDep) -> LogOut:
    run = _get_run_in_org(db, run_id, org.id)
    # Feature runs have no CI log — return empty string rather than None
    # so the LogOut schema (which types ci_log as str) stays valid.
    return LogOut(ci_log=run.ci_log or "")


@router.post(
    "/runs/{run_id}/rerun",
    response_model=RunOut,
    status_code=status.HTTP_202_ACCEPTED,
)
def rerun_run(run_id: str, db: DbDep, org: OrgDep) -> RunOut:
    """Queue a new Run with the same inputs as `run_id`.

    Useful when a run failed for a transient reason (provider outage, a
    bad webhook payload, the user just wants to try again with different
    `*_MODEL_ID` settings). The new Run is a fresh row — same project,
    same inputs, but no output fields populated and a new id.

    GitHub-specific fields (`github_run_id`, `github_run_url`,
    `github_installation_id`) are NOT copied — those are webhook
    artifacts and shouldn't carry over to a manual retry.

    Admission control applies; if the project is at its concurrency
    cap or has burned its monthly token budget, this returns 429.
    """
    source = _get_run_in_org(db, run_id, org.id)
    project = db.get(Project, source.project_id)
    if project is None:
        # Defensive: _get_run_in_org already filtered by org, so a missing
        # project here means the row was deleted between checks.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="project not found"
        )

    decision = check_admission(db, project)
    if not decision.admitted:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=decision.reason,
        )

    new_run = Run(
        project_id=source.project_id,
        status=RunStatus.QUEUED.value,
        run_type=source.run_type,
        head_branch=source.head_branch,
        test_command=source.test_command,
        user_task=source.user_task,
        ci_log=source.ci_log,
        feature_spec=source.feature_spec,
    )
    db.add(new_run)
    db.commit()
    db.refresh(new_run)

    dispatch_run_repair(new_run.id)
    return RunOut.from_orm_row(new_run)


# ----- helpers ----------------------------------------------------------


def _get_run_in_org(db, run_id: str, org_id: str) -> Run:
    run = db.execute(
        select(Run)
        .join(Project, Run.project_id == Project.id)
        .where(Run.id == run_id, Project.organization_id == org_id)
    ).scalar_one_or_none()
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="run not found"
        )
    return run
