from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class WorkspaceState(StrEnum):
    CREATING = "creating"
    READY = "ready"
    DESTROYED = "destroyed"
    ERROR = "error"


class CommandVerdict(StrEnum):
    ALLOWED = "allowed"
    REQUIRES_APPROVAL = "requires_approval"
    DENIED = "denied"


class Workspace(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str
    container_id: str
    repo_url: str
    branch: str
    workdir: str = "/workspace/repo"
    base_commit: str | None = None
    state: WorkspaceState = WorkspaceState.CREATING
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class CommandResult(BaseModel):
    command: str
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int
    truncated: bool = False

    @property
    def ok(self) -> bool:
        return self.exit_code == 0


class SafetyDecision(BaseModel):
    verdict: CommandVerdict
    matched_rule: str | None = None
    reason: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
