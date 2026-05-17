"""ORM models. Multi-tenant by `organization_id`; single-tenant auth for MVP."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.db import Base


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    ERROR = "error"
    MAX_ITERATIONS_REACHED = "max_iterations_reached"


class RunType(StrEnum):
    CI_REPAIR = "ci_repair"
    """Failing CI log → diagnose root cause → patch → validate → PR."""
    FEATURE_IMPLEMENTATION = "feature_implementation"
    """Prose spec → plan → implement → validate against the test command
    that defines 'done' → PR."""


class StepStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


class StepName(StrEnum):
    INDEX = "index"
    DEBUG = "debug"
    PATCH = "patch"
    VALIDATE = "validate"
    AUDIT = "audit"
    DOC = "doc"


def _uuid() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    return datetime.now(UTC)


# ----- Organization + Project ------------------------------------------


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False
    )

    projects: Mapped[list[Project]] = relationship(
        back_populates="organization", cascade="all, delete-orphan"
    )


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    repo_url: Mapped[str] = mapped_column(String(500), nullable=False)
    default_branch: Mapped[str] = mapped_column(String(255), default="main")

    # ----- GitHub auto-repair (Phase 8) ----------------------------------
    # `owner/repo` parsed from repo_url at create time. Used as the lookup
    # key for incoming `workflow_run` webhooks — much faster + less ambiguous
    # than matching on repo_url with all its scheme/trailing-slash variants.
    github_full_name: Mapped[str | None] = mapped_column(
        String(255), nullable=True, index=True, default=None
    )
    # Validation command to run when auto-triggered. Required for auto-repair
    # to fire (the pipeline needs a way to verify the fix).
    default_test_command: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    # Per-project opt-in. Even when the webhook + token are wired, repairs
    # only fire if the project says so.
    auto_repair_enabled: Mapped[bool] = mapped_column(
        default=False, nullable=False
    )

    # ----- Admission control (Phase 12.5) --------------------------------
    # Cap on simultaneously queued+running runs for this project. None =
    # unlimited (existing behaviour). When set, the dispatcher refuses
    # new admissions until in-flight runs drain.
    max_concurrent_runs: Mapped[int | None] = mapped_column(
        Integer, nullable=True, default=None
    )
    # Cumulative input+output tokens consumed in the current calendar
    # month (UTC). None = unlimited. When set, runs whose project has
    # already burned through the budget are refused with a 429 — protects
    # against a flaky test that keeps re-failing and triggering repairs.
    monthly_token_budget: Mapped[int | None] = mapped_column(
        Integer, nullable=True, default=None
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False
    )

    organization: Mapped[Organization] = relationship(back_populates="projects")
    runs: Mapped[list[Run]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="desc(Run.created_at)",
    )


# ----- Run + RunStep ---------------------------------------------------


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )

    status: Mapped[str] = mapped_column(
        String(40), default=RunStatus.QUEUED.value, nullable=False, index=True
    )

    # Discriminator: which pipeline ran for this row.
    # "ci_repair" expects `ci_log` to be set; "feature_implementation"
    # expects `feature_spec`. Exactly one of the two is non-null,
    # enforced at the API layer.
    run_type: Mapped[str] = mapped_column(
        String(40),
        default=RunType.CI_REPAIR.value,
        nullable=False,
    )

    # Input — what was requested
    head_branch: Mapped[str] = mapped_column(String(255), nullable=False)
    head_sha: Mapped[str | None] = mapped_column(String(64), default=None)
    test_command: Mapped[str] = mapped_column(Text, nullable=False)
    user_task: Mapped[str | None] = mapped_column(Text, default=None)
    ci_log: Mapped[str | None] = mapped_column(Text, default=None)
    feature_spec: Mapped[str | None] = mapped_column(Text, default=None)
    github_run_id: Mapped[int | None] = mapped_column(Integer, default=None, index=True)
    github_run_url: Mapped[str | None] = mapped_column(String(500), default=None)
    # Persisted so `default_workspace_factory` can mint a fresh installation
    # token at pipeline-start time — the webhook's token would be expired by
    # then (10min lifetime, pipelines run for minutes).
    github_installation_id: Mapped[int | None] = mapped_column(
        Integer, default=None
    )

    # Output — populated by the worker
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    final_diagnosis: Mapped[str | None] = mapped_column(Text, default=None)
    final_fix_summary: Mapped[str | None] = mapped_column(Text, default=None)
    final_diff: Mapped[str | None] = mapped_column(Text, default=None)
    pr_url: Mapped[str | None] = mapped_column(String(500), default=None)
    pr_number: Mapped[int | None] = mapped_column(Integer, default=None)
    audit_approved: Mapped[bool | None] = mapped_column(default=None)
    audit_risks_json: Mapped[list | None] = mapped_column(JSON, default=None)
    documentation_json: Mapped[dict | None] = mapped_column(JSON, default=None)

    # Token usage
    tokens_input: Mapped[int] = mapped_column(Integer, default=0)
    tokens_output: Mapped[int] = mapped_column(Integer, default=0)
    tokens_cache_read: Mapped[int] = mapped_column(Integer, default=0)
    tokens_cache_write: Mapped[int] = mapped_column(Integer, default=0)

    # Error / lifecycle
    error: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )

    project: Mapped[Project] = relationship(back_populates="runs")
    steps: Mapped[list[RunStep]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="RunStep.sequence",
    )


class RunStep(Base):
    __tablename__ = "run_steps"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), index=True
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    """Ordering across all steps in the run, 1-based."""

    step_name: Mapped[str] = mapped_column(String(40), nullable=False)
    attempt_number: Mapped[int | None] = mapped_column(Integer, default=None)
    """Set for per-attempt steps (debug/patch/validate). None for the
    one-shot steps (index/audit/doc)."""

    status: Mapped[str] = mapped_column(
        String(40), default=StepStatus.SUCCESS.value, nullable=False
    )
    output_json: Mapped[dict | None] = mapped_column(JSON, default=None)
    """Serialized agent output (Diagnosis, Patch, etc.)."""
    error: Mapped[str | None] = mapped_column(Text, default=None)

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )

    run: Mapped[Run] = relationship(back_populates="steps")
