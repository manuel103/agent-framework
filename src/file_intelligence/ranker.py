from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from file_intelligence.models import FileRanking, RankedFile, RankingReason, RepoIndex
from file_intelligence.signals import (
    extract_keywords,
    extract_log_paths,
    extract_stack_trace_paths,
    score_grep_matches,
    score_import_neighbors,
    score_log_mentions,
    score_recent_git_changes,
    score_stack_trace_files,
    score_test_source_pairs,
)

if TYPE_CHECKING:
    from workspace_runtime.workspace import WorkspaceHandle

log = logging.getLogger(__name__)


@dataclass
class RankerConfig:
    top_n: int = 10
    grep_keyword_limit: int = 15
    git_recent_commits: int = 5


class FileRanker:
    """Combine signal contributions into a ranked file list.

    The ranker doesn't itself talk to the workspace — it accepts a pre-built
    RepoIndex and a WorkspaceHandle (used only for live signals like grep
    and git log). This makes ranking unit-testable with a stub workspace.
    """

    def __init__(self, config: RankerConfig | None = None) -> None:
        self._config = config or RankerConfig()

    def rank(
        self,
        *,
        index: RepoIndex,
        ci_log: str,
        workspace: WorkspaceHandle,
    ) -> FileRanking:
        if not index.files:
            return FileRanking(files=[])

        stack_paths = extract_stack_trace_paths(ci_log)
        log_paths = extract_log_paths(ci_log)
        keywords = extract_keywords(ci_log, limit=self._config.grep_keyword_limit)
        log.debug(
            "ranker: stack=%d log=%d keywords=%d",
            len(stack_paths),
            len(log_paths),
            len(keywords),
        )

        contributions: dict[str, list[RankingReason]] = defaultdict(list)

        # Strong signals from the log
        for path, reasons in score_stack_trace_files(stack_paths, index).items():
            contributions[path].extend(reasons)
        for path, reasons in score_log_mentions(log_paths, stack_paths, index).items():
            contributions[path].extend(reasons)

        # Live signals from the workspace
        for path, reasons in score_grep_matches(workspace, keywords, index).items():
            contributions[path].extend(reasons)
        for path, reasons in score_recent_git_changes(
            workspace, index, commits=self._config.git_recent_commits
        ).items():
            contributions[path].extend(reasons)

        # Graph-derived signals: only relevant if we have a seed
        seed_paths = [p for p in contributions if any(
            r.signal in ("stack_trace", "log_mention") for r in contributions[p]
        )]
        if seed_paths:
            for path, reasons in score_import_neighbors(seed_paths, index).items():
                contributions[path].extend(reasons)
            for path, reasons in score_test_source_pairs(seed_paths, index).items():
                contributions[path].extend(reasons)

        ranked = [
            RankedFile(
                path=path,
                score=sum(r.weight for r in reasons),
                reasons=reasons,
            )
            for path, reasons in contributions.items()
        ]
        ranked.sort(key=lambda r: (-r.score, r.path))
        return FileRanking(files=ranked)
