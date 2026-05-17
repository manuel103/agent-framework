"""Typed GitHub API responses we actually consume.

We don't try to model the full GitHub schema — only the fields used by the
repair flow. This keeps drift cheap when GitHub adds fields.
"""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RunStatus(StrEnum):
    """`status` field on a workflow run. Terminal vs in-progress."""

    QUEUED = "queued"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    REQUESTED = "requested"
    WAITING = "waiting"
    PENDING = "pending"


class JobConclusion(StrEnum):
    """`conclusion` field on a workflow run or job (only set when status is `completed`)."""

    SUCCESS = "success"
    FAILURE = "failure"
    NEUTRAL = "neutral"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"
    TIMED_OUT = "timed_out"
    ACTION_REQUIRED = "action_required"
    STALE = "stale"


class WorkflowRun(BaseModel):
    """Subset of GET /repos/{owner}/{repo}/actions/runs/{run_id}."""

    model_config = ConfigDict(extra="ignore")

    id: int
    name: str | None = None
    head_branch: str
    head_sha: str
    status: RunStatus
    conclusion: JobConclusion | None = None
    workflow_id: int | None = None
    run_number: int | None = None
    html_url: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @property
    def short_sha(self) -> str:
        return self.head_sha[:7]

    @property
    def failed(self) -> bool:
        return (
            self.status == RunStatus.COMPLETED
            and self.conclusion in (JobConclusion.FAILURE, JobConclusion.TIMED_OUT)
        )


class FailingJob(BaseModel):
    """Subset of one job within a workflow run."""

    model_config = ConfigDict(extra="ignore")

    id: int
    name: str
    conclusion: JobConclusion | None = None
    html_url: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None

    @property
    def failed(self) -> bool:
        return self.conclusion in (JobConclusion.FAILURE, JobConclusion.TIMED_OUT)


class JobLogs(BaseModel):
    """Fetched log text for one failing job."""

    job_id: int
    job_name: str
    content: str
    total_lines: int
    """Total lines in the raw log, before any tailing applied by the caller."""


class RepoInfo(BaseModel):
    """Subset of GET /repos/{owner}/{repo}."""

    model_config = ConfigDict(extra="ignore")

    name: str
    full_name: str
    default_branch: str
    clone_url: str
    html_url: str


class CreatedPullRequest(BaseModel):
    """Subset of POST /repos/{owner}/{repo}/pulls response.

    GitHub returns `head` and `base` as nested objects (`{"ref": "...", ...}`);
    we extract the ref string so consumers can treat them as plain branch names.
    """

    model_config = ConfigDict(extra="ignore")

    number: int
    html_url: str
    title: str
    head: str = Field(description="Head ref (branch).")
    base: str = Field(description="Base ref (branch).")

    @field_validator("head", "base", mode="before")
    @classmethod
    def _extract_ref(cls, value: Any) -> str:
        if isinstance(value, dict):
            ref = value.get("ref")
            if not isinstance(ref, str):
                raise ValueError(f"head/base object has no ref: {value!r}")
            return ref
        return value
