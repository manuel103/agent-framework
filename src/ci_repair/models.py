from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class RepairStatus(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    MAX_ITERATIONS_REACHED = "max_iterations_reached"
    ERROR = "error"


class RepairAttempt(BaseModel):
    iteration: int
    diagnosis: str | None = None
    fix_summary: str | None = None
    validation_passed: bool
    validation_exit_code: int | None = None
    validation_stdout: str = ""
    validation_stderr: str = ""


class TokenUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0

    def add(self, other: "TokenUsage") -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_creation_input_tokens += other.cache_creation_input_tokens
        self.cache_read_input_tokens += other.cache_read_input_tokens


class RepairResult(BaseModel):
    status: RepairStatus
    attempts: list[RepairAttempt] = Field(default_factory=list)
    diff: str = ""
    final_diagnosis: str | None = None
    final_fix_summary: str | None = None
    error_message: str | None = None
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
    usage: TokenUsage = Field(default_factory=TokenUsage)

    @property
    def succeeded(self) -> bool:
        return self.status == RepairStatus.SUCCESS

    @property
    def iterations(self) -> int:
        return len(self.attempts)
