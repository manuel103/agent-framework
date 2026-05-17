"""Workflow message types and the final PipelineResult.

Topology (each `→ MessageType →` is the type that flows on that edge):

    IndexExecutor    → PlanContext      → DebugExecutor
    DebugExecutor    → AttemptContext   → PatchExecutor
    PatchExecutor    → PatchedAttempt   → ValidateExecutor
    ValidateExecutor → ValidatedAttempt → RouterExecutor
    RouterExecutor   → PlanContext      → DebugExecutor (retry back-edge)
    RouterExecutor   → ValidatedAttempt → AuditExecutor (success path)
    AuditExecutor    → AuditedAttempt   → DocExecutor
    DocExecutor      → PipelineResult (yielded)

These models use **composition, not inheritance** on purpose. agent_framework
dispatches handlers by MRO — a `class B(A)` instance routed to a handler that
accepts `A` will match `A`'s handler too, which would mis-route the retry
back-edge (a `ValidatedAttempt` would match a `PlanContext` handler).
"""
from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from ci_agents.models import (
    AuditResult,
    Diagnosis,
    Patch,
    RepairDocumentation,
)
from ci_repair.models import RepairStatus, TokenUsage
from file_intelligence.models import FileRanking


class PipelineInputs(BaseModel):
    """The initial message that kicks off the workflow.

    Only pickleable data goes here — the workspace flows to executors via
    constructor closure (it holds a Docker socket and can't be deepcopied,
    which agent_framework does between supersteps).

    Two modes share this message:
      * CI repair: `ci_log` set, `feature_spec` None.
      * Feature implementation: `feature_spec` set, `ci_log` None.

    Exactly one is non-empty — enforced at the API layer.
    """

    test_command: str
    user_task: str | None = None
    ci_log: str | None = None
    feature_spec: str | None = None


class PlanContext(BaseModel):
    """Initial state per attempt. Sent from IndexExecutor or RouterExecutor."""

    inputs: PipelineInputs
    ranking: FileRanking
    attempt_number: int = 1
    prior_failures: list[str] = Field(default_factory=list)


class AttemptContext(BaseModel):
    """DebugExecutor → PatchExecutor. The plan plus a fresh diagnosis."""

    plan: PlanContext
    diagnosis: Diagnosis

    # Convenience accessors so executors don't dot through `.plan.inputs.foo`
    @property
    def inputs(self) -> PipelineInputs:
        return self.plan.inputs

    @property
    def attempt_number(self) -> int:
        return self.plan.attempt_number

    @property
    def prior_failures(self) -> list[str]:
        return self.plan.prior_failures


class PatchedAttempt(BaseModel):
    """PatchExecutor → ValidateExecutor. Adds the applied patch."""

    attempt: AttemptContext
    patch: Patch

    @property
    def diagnosis(self) -> Diagnosis:
        return self.attempt.diagnosis

    @property
    def inputs(self) -> PipelineInputs:
        return self.attempt.inputs

    @property
    def attempt_number(self) -> int:
        return self.attempt.attempt_number

    @property
    def plan(self) -> PlanContext:
        return self.attempt.plan


class ValidatedAttempt(BaseModel):
    """ValidateExecutor → RouterExecutor. Adds the test command result."""

    patched: PatchedAttempt
    passed: bool
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int

    @property
    def attempt(self) -> AttemptContext:
        return self.patched.attempt

    @property
    def diagnosis(self) -> Diagnosis:
        return self.patched.diagnosis

    @property
    def patch(self) -> Patch:
        return self.patched.patch

    @property
    def inputs(self) -> PipelineInputs:
        return self.patched.inputs

    @property
    def attempt_number(self) -> int:
        return self.patched.attempt_number

    @property
    def plan(self) -> PlanContext:
        return self.patched.plan


class AuditedAttempt(BaseModel):
    """AuditExecutor → DocExecutor. Adds the security audit."""

    validated: ValidatedAttempt
    audit: AuditResult

    @property
    def diagnosis(self) -> Diagnosis:
        return self.validated.diagnosis

    @property
    def patch(self) -> Patch:
        return self.validated.patch

    @property
    def inputs(self) -> PipelineInputs:
        return self.validated.inputs


class PipelineResult(BaseModel):
    """Final output yielded by the workflow."""

    status: RepairStatus
    diagnosis: Diagnosis | None = None
    patch: Patch | None = None
    attempts: list[ValidatedAttempt] = Field(default_factory=list)
    audit: AuditResult | None = None
    documentation: RepairDocumentation | None = None
    final_diff: str = ""
    error: str | None = None
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
    usage: TokenUsage = Field(default_factory=TokenUsage)

    @property
    def succeeded(self) -> bool:
        return self.status == RepairStatus.SUCCESS

    @property
    def attempt_count(self) -> int:
        return len(self.attempts)
