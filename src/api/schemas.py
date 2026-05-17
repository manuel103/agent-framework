"""Pydantic request/response models for the HTTP API.

Distinct from the ORM models — these are the wire format. Keeping them
separate lets the DB schema evolve without breaking clients.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from api.models import RunStatus, RunType, StepName, StepStatus

# ----- shared --------------------------------------------------------------


class _OrmModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ----- Project ---------------------------------------------------------


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    repo_url: str = Field(min_length=1, max_length=500)
    default_branch: str = Field(default="main", max_length=255)
    default_test_command: str | None = Field(default=None)
    auto_repair_enabled: bool = Field(default=False)
    max_concurrent_runs: int | None = Field(default=None, ge=1)
    monthly_token_budget: int | None = Field(default=None, ge=1)


class ProjectUpdate(BaseModel):
    """Partial update — only present fields are written."""

    default_branch: str | None = Field(default=None, max_length=255)
    default_test_command: str | None = Field(default=None)
    auto_repair_enabled: bool | None = Field(default=None)
    max_concurrent_runs: int | None = Field(default=None, ge=1)
    monthly_token_budget: int | None = Field(default=None, ge=1)


class ProjectOut(_OrmModel):
    id: str
    name: str
    repo_url: str
    default_branch: str
    github_full_name: str | None
    default_test_command: str | None
    auto_repair_enabled: bool
    max_concurrent_runs: int | None
    monthly_token_budget: int | None
    created_at: datetime


# ----- Run -------------------------------------------------------------


class RunCreate(BaseModel):
    """Create either a CI repair (provide `ci_log`) or a feature
    implementation (provide `feature_spec`). Exactly one is required."""

    head_branch: str = Field(
        default="",
        description="Branch to clone and work on. Defaults to project's default_branch.",
    )
    test_command: str = Field(
        min_length=1,
        description="Validation command. For features, the command whose "
        "passing exit code defines 'done'.",
    )
    ci_log: str | None = Field(
        default=None,
        description="Failing CI output to repair. Mutually exclusive with feature_spec.",
    )
    feature_spec: str | None = Field(
        default=None,
        description="Prose description of the feature to implement. Mutually "
        "exclusive with ci_log.",
    )
    user_task: str | None = Field(default=None, description="Optional operator note.")
    github_run_id: int | None = Field(default=None)
    github_run_url: str | None = Field(default=None)

    @model_validator(mode="after")
    def _exactly_one_input(self) -> RunCreate:
        ci = (self.ci_log or "").strip()
        spec = (self.feature_spec or "").strip()
        if bool(ci) == bool(spec):
            raise ValueError(
                "exactly one of `ci_log` or `feature_spec` must be provided"
            )
        return self

    @property
    def run_type(self) -> RunType:
        return (
            RunType.CI_REPAIR
            if (self.ci_log or "").strip()
            else RunType.FEATURE_IMPLEMENTATION
        )


class RunStepOut(_OrmModel):
    id: str
    sequence: int
    step_name: StepName
    attempt_number: int | None
    status: StepStatus
    output_json: dict | None
    error: str | None
    started_at: datetime | None
    completed_at: datetime | None


class TokenUsageOut(BaseModel):
    input: int
    output: int
    cache_read: int
    cache_write: int


class RunOut(_OrmModel):
    id: str
    project_id: str
    status: RunStatus
    run_type: RunType
    head_branch: str
    head_sha: str | None
    test_command: str
    user_task: str | None
    feature_spec: str | None
    github_run_id: int | None
    github_run_url: str | None

    attempt_count: int
    final_diagnosis: str | None
    final_fix_summary: str | None
    pr_url: str | None
    pr_number: int | None
    audit_approved: bool | None
    audit_risks: list[dict[str, Any]] | None = Field(default=None, alias="audit_risks_json")
    documentation: dict | None = Field(default=None, alias="documentation_json")

    error: str | None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    completed_at: datetime | None

    tokens: TokenUsageOut | None = None

    @classmethod
    def from_orm_row(cls, run) -> RunOut:
        return cls.model_validate(
            {
                "id": run.id,
                "project_id": run.project_id,
                "status": run.status,
                "run_type": run.run_type,
                "head_branch": run.head_branch,
                "head_sha": run.head_sha,
                "test_command": run.test_command,
                "user_task": run.user_task,
                "feature_spec": run.feature_spec,
                "github_run_id": run.github_run_id,
                "github_run_url": run.github_run_url,
                "attempt_count": run.attempt_count,
                "final_diagnosis": run.final_diagnosis,
                "final_fix_summary": run.final_fix_summary,
                "pr_url": run.pr_url,
                "pr_number": run.pr_number,
                "audit_approved": run.audit_approved,
                "audit_risks_json": run.audit_risks_json,
                "documentation_json": run.documentation_json,
                "error": run.error,
                "created_at": run.created_at,
                "updated_at": run.updated_at,
                "started_at": run.started_at,
                "completed_at": run.completed_at,
                "tokens": {
                    "input": run.tokens_input,
                    "output": run.tokens_output,
                    "cache_read": run.tokens_cache_read,
                    "cache_write": run.tokens_cache_write,
                },
            }
        )


class RunListItem(_OrmModel):
    """Compact projection for `GET /runs` and project sub-resource lists."""

    id: str
    project_id: str
    status: RunStatus
    run_type: RunType
    head_branch: str
    test_command: str
    attempt_count: int
    final_diagnosis: str | None
    pr_number: int | None
    pr_url: str | None
    error: str | None
    created_at: datetime
    completed_at: datetime | None


class DiffOut(BaseModel):
    diff: str


class LogOut(BaseModel):
    ci_log: str
