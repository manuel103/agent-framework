from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class Language(StrEnum):
    PYTHON = "python"
    JAVASCRIPT = "javascript"
    TYPESCRIPT = "typescript"
    OTHER = "other"


class FileRecord(BaseModel):
    """One indexed source file in the repo."""

    path: str                       # workspace-relative POSIX path
    language: Language
    size_bytes: int
    imports: list[str] = Field(default_factory=list)
    """Workspace-relative paths this file imports, when resolvable."""
    raw_import_targets: list[str] = Field(default_factory=list)
    """Raw import strings as written in source (e.g. 'src.auth.session')."""


class RepoIndex(BaseModel):
    """Structural snapshot of the repo. Independent of any failure."""

    files: list[FileRecord] = Field(default_factory=list)
    import_graph: dict[str, list[str]] = Field(default_factory=dict)
    """path -> list of paths this file imports."""
    reverse_import_graph: dict[str, list[str]] = Field(default_factory=dict)
    """path -> list of paths that import this file."""

    def get(self, path: str) -> FileRecord | None:
        for f in self.files:
            if f.path == path:
                return f
        return None

    def has(self, path: str) -> bool:
        return self.get(path) is not None


class RankingReason(BaseModel):
    """One reason a file scored well — for explainability."""

    signal: str
    detail: str
    weight: float


class RankedFile(BaseModel):
    path: str
    score: float
    reasons: list[RankingReason] = Field(default_factory=list)

    @property
    def reason_summary(self) -> str:
        if not self.reasons:
            return ""
        # Most-impactful reason first
        top = max(self.reasons, key=lambda r: r.weight)
        return top.detail


class FileRanking(BaseModel):
    """Ordered list of candidate files for a given failure.

    Sorted by `score` descending. `files` may be empty if the indexer found
    nothing or the failure log had no usable signals.
    """

    files: list[RankedFile] = Field(default_factory=list)

    def top_n(self, n: int) -> list[RankedFile]:
        return self.files[:n]

    def top_paths(self, n: int) -> list[str]:
        return [f.path for f in self.top_n(n)]
