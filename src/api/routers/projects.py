from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from api.deps import DbDep, OrgDep
from api.models import Project
from api.schemas import ProjectCreate, ProjectOut, ProjectUpdate
from api.services.github_full_name import parse_github_full_name

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post(
    "",
    response_model=ProjectOut,
    status_code=status.HTTP_201_CREATED,
)
def create_project(payload: ProjectCreate, db: DbDep, org: OrgDep) -> Project:
    project = Project(
        organization_id=org.id,
        name=payload.name,
        repo_url=payload.repo_url,
        default_branch=payload.default_branch,
        default_test_command=payload.default_test_command,
        auto_repair_enabled=payload.auto_repair_enabled,
        max_concurrent_runs=payload.max_concurrent_runs,
        monthly_token_budget=payload.monthly_token_budget,
        github_full_name=parse_github_full_name(payload.repo_url),
    )
    db.add(project)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"project with name {payload.name!r} already exists in this org",
        ) from exc
    db.refresh(project)
    return project


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(
    project_id: str, payload: ProjectUpdate, db: DbDep, org: OrgDep
) -> Project:
    project = db.get(Project, project_id)
    if project is None or project.organization_id != org.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="project not found"
        )
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        setattr(project, field, value)
    db.commit()
    db.refresh(project)
    return project


@router.get("", response_model=list[ProjectOut])
def list_projects(db: DbDep, org: OrgDep) -> list[Project]:
    return list(
        db.execute(
            select(Project)
            .where(Project.organization_id == org.id)
            .order_by(Project.created_at.desc())
        )
        .scalars()
        .all()
    )


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: str, db: DbDep, org: OrgDep) -> Project:
    project = db.get(Project, project_id)
    if project is None or project.organization_id != org.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="project not found"
        )
    return project


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: str, db: DbDep, org: OrgDep) -> None:
    project = db.get(Project, project_id)
    if project is None or project.organization_id != org.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="project not found"
        )
    db.delete(project)
    db.commit()
