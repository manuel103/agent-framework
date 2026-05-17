"""Typed outputs of each specialized agent.

Every agent in this package emits a Pydantic model. The orchestrator pipes
these between executors; nothing here knows about the workflow framework,
the LLM client, or Docker.
"""
from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

# ----- Debugger ---------------------------------------------------------


class Evidence(BaseModel):
    """One piece of supporting evidence for the diagnosis."""

    statement: str
    source: str
    """Where the evidence comes from. Examples: "stack trace", "test \
assertion", "file content src/auth/session.py:42"."""


class Diagnosis(BaseModel):
    root_cause_hypothesis: str
    """One-sentence statement of the defect, specific enough to be falsified."""

    evidence: list[Evidence] = Field(default_factory=list)
    """Concrete supporting facts. Bad diagnoses have empty or vague evidence."""

    files_to_modify: list[str] = Field(default_factory=list)
    """Workspace-relative paths the CodeWriter should change."""

    recommended_fix: str
    """One paragraph describing what to change, not the workflow to follow."""

    confidence: float = Field(ge=0.0, le=1.0, default=0.5)


# ----- CodeWriter -------------------------------------------------------


class FileOperation(StrEnum):
    REPLACE = "replace"
    CREATE = "create"
    DELETE = "delete"


class FileChange(BaseModel):
    path: str
    operation: FileOperation
    new_content: str | None = None
    """Full file content. Required for `replace` and `create`, must be None \
for `delete`."""


class Patch(BaseModel):
    changes: list[FileChange] = Field(default_factory=list)
    summary: str
    """One-paragraph human-readable description of the diff."""

    def total_bytes(self) -> int:
        return sum(len(c.new_content or "") for c in self.changes)


# ----- SecurityAuditor --------------------------------------------------


class RiskSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Risk(BaseModel):
    severity: RiskSeverity
    category: str
    """Short category tag — e.g. "secrets", "auth_bypass", "shell_injection", \
"unsafe_eval", "dependency_risk", "permission_change"."""
    detail: str


class AuditResult(BaseModel):
    approved: bool
    """False if any high-severity risk was found."""
    risks: list[Risk] = Field(default_factory=list)
    notes: str = ""


# ----- DocumentationAgent -----------------------------------------------


class RepairDocumentation(BaseModel):
    pr_title: str
    """Under 70 chars — title-case, present tense."""
    pr_description: str
    """Markdown body suitable for a PR description."""
    root_cause_summary: str
    fix_summary: str
    test_evidence: str
    """How we know the fix works — the validation command and result."""
    risk_notes: str
    """Pulled from the audit + the diagnosis confidence."""
