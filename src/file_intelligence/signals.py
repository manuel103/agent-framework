"""Signal extractors: pure functions over (log, index, workspace).

Each signal returns evidence weighted by strength. The FileRanker sums
weighted contributions across signals per candidate path. Keeping these as
small pure functions makes the ranker's behavior easy to unit-test.
"""
from __future__ import annotations

import logging
import re
import shlex
from collections import defaultdict
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from file_intelligence.models import RankingReason, RepoIndex

if TYPE_CHECKING:
    from workspace_runtime.workspace import WorkspaceHandle

log = logging.getLogger(__name__)


# ----- log parsing -------------------------------------------------------

# Stack-trace patterns. Different languages format traces differently, but
# they all encode (path, line) pairs. We accept anything that *looks like*
# a relative-ish path with a recognized source extension.
_PATH_TOKEN_RE = re.compile(
    r"""(?x)
    (?P<path>
        (?:[A-Za-z0-9_./\\-]+/)+                # at least one slash
        [A-Za-z0-9_.\\-]+
        \.(?: py | pyi | js | mjs | cjs | jsx | ts | tsx | java | go | rs | rb )
    )
    """,
)

_STACK_TRACE_RE = re.compile(
    r"""(?x)
    (?:
        # Python: File "path", line N
        File \s+ "(?P<path1>[^"]+)" ,?\s* line \s+ \d+
        # JS/TS:  at fn (path:line:col)
        | at \s+ .+? \( (?P<path2>[^):]+) : \d+(:\d+)? \)
        # Generic path:line (covers many test runners)
        | (?P<path3> [A-Za-z0-9_./\\-]+ \. (?:py|pyi|js|mjs|cjs|jsx|ts|tsx) ) : \d+
    )
    """,
)

# Identifier-like tokens (5+ chars, starting with a letter). Catches all of
# PascalCase, camelCase, snake_case, and test_-prefixed names; we lean on
# the stop-word list rather than a tight regex to keep this readable.
_IDENTIFIER_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9_]{4,})\b")

# Stop words to filter out from identifier candidates — common log tokens
# that aren't useful as search terms.
_STOP_IDENTIFIERS = {
    "error", "Error", "Exception", "exception", "Traceback", "traceback",
    "warning", "Warning", "test", "tests", "failed", "FAILED", "passed",
    "PASSED", "stderr", "stdout", "module", "import", "ImportError",
    "AssertionError", "TypeError", "ValueError", "KeyError", "AttributeError",
    "FileNotFoundError", "RuntimeError", "NameError", "IndexError",
    "function", "class", "method", "object", "Object",
    "true", "false", "True", "False", "None", "null", "undefined",
}


def extract_stack_trace_paths(ci_log: str) -> list[str]:
    """Paths that appear in a stack-trace-style location (path:line)."""
    out: list[str] = []
    seen: set[str] = set()
    for m in _STACK_TRACE_RE.finditer(ci_log):
        path = m.group("path1") or m.group("path2") or m.group("path3")
        if path and path not in seen:
            seen.add(path)
            out.append(_normalize_log_path(path))
    return out


def extract_log_paths(ci_log: str) -> list[str]:
    """Any path-shaped token in the log (broader than stack trace)."""
    out: list[str] = []
    seen: set[str] = set()
    for m in _PATH_TOKEN_RE.finditer(ci_log):
        path = _normalize_log_path(m.group("path"))
        if path not in seen:
            seen.add(path)
            out.append(path)
    return out


def extract_keywords(ci_log: str, limit: int = 20) -> list[str]:
    """Identifier-shaped tokens worth grep-ing for in the repo."""
    counts: dict[str, int] = defaultdict(int)
    for m in _IDENTIFIER_RE.finditer(ci_log):
        token = m.group(1)
        if token in _STOP_IDENTIFIERS:
            continue
        counts[token] += 1
    ranked = sorted(counts.items(), key=lambda x: (-x[1], x[0]))
    return [t for t, _ in ranked[:limit]]


def _normalize_log_path(path: str) -> str:
    """Normalize a log-derived path to the workspace-relative form we index.

    Strip leading "./", absolute-prefix segments, and Windows backslashes.
    Best-effort — paths that originate outside the workspace (`/usr/local/...`)
    are left intact and won't match the index.
    """
    p = path.replace("\\", "/")
    if p.startswith("./"):
        p = p[2:]
    return p


# ----- signal scoring ---------------------------------------------------


def score_stack_trace_files(
    stack_paths: list[str],
    index: RepoIndex,
) -> dict[str, list[RankingReason]]:
    """Files explicitly named in the stack trace. Strongest signal."""
    out: dict[str, list[RankingReason]] = defaultdict(list)
    for raw in stack_paths:
        match = _best_match(raw, index)
        if match is None:
            continue
        out[match].append(
            RankingReason(
                signal="stack_trace",
                detail=f"named in stack trace as {raw!r}",
                weight=1.0,
            )
        )
    return out


def score_log_mentions(
    log_paths: list[str],
    stack_paths: list[str],
    index: RepoIndex,
) -> dict[str, list[RankingReason]]:
    """Path-shaped tokens elsewhere in the log (not on a stack-trace line)."""
    out: dict[str, list[RankingReason]] = defaultdict(list)
    stack_set = set(stack_paths)
    for raw in log_paths:
        if raw in stack_set:
            continue  # already counted by score_stack_trace_files
        match = _best_match(raw, index)
        if match is None:
            continue
        out[match].append(
            RankingReason(
                signal="log_mention",
                detail=f"mentioned in log as {raw!r}",
                weight=0.7,
            )
        )
    return out


def score_grep_matches(
    workspace: WorkspaceHandle,
    keywords: list[str],
    index: RepoIndex,
    *,
    per_keyword_cap: int = 10,
    weight_per_match: float = 0.15,
    weight_cap_per_file: float = 0.6,
) -> dict[str, list[RankingReason]]:
    """Files containing keywords from the log.

    Uses ripgrep inside the workspace. Caps matches per keyword to avoid
    over-counting common identifiers, and caps total weight per file.
    """
    if not keywords:
        return {}

    indexed_paths = {f.path for f in index.files}
    if not indexed_paths:
        return {}

    out: dict[str, list[RankingReason]] = defaultdict(list)
    for keyword in keywords:
        hits = _ripgrep_files(workspace, keyword, per_keyword_cap)
        for path in hits:
            if path not in indexed_paths:
                continue
            existing = sum(r.weight for r in out[path] if r.signal == "grep")
            if existing >= weight_cap_per_file:
                continue
            out[path].append(
                RankingReason(
                    signal="grep",
                    detail=f"contains keyword {keyword!r}",
                    weight=weight_per_match,
                )
            )
    return out


def score_import_neighbors(
    seed_paths: list[str],
    index: RepoIndex,
) -> dict[str, list[RankingReason]]:
    """Files connected to seed_paths via the import graph (in or out)."""
    out: dict[str, list[RankingReason]] = defaultdict(list)
    seed_set = set(seed_paths)
    for seed in seed_paths:
        for tgt in index.import_graph.get(seed, []):
            if tgt in seed_set:
                continue
            out[tgt].append(
                RankingReason(
                    signal="import_graph",
                    detail=f"imported by {seed}",
                    weight=0.4,
                )
            )
        for src in index.reverse_import_graph.get(seed, []):
            if src in seed_set:
                continue
            out[src].append(
                RankingReason(
                    signal="import_graph",
                    detail=f"imports {seed}",
                    weight=0.3,
                )
            )
    return out


def score_test_source_pairs(
    seed_paths: list[str],
    index: RepoIndex,
) -> dict[str, list[RankingReason]]:
    """Pair test files with their source (and vice versa) by naming."""
    out: dict[str, list[RankingReason]] = defaultdict(list)
    indexed = {f.path for f in index.files}
    for seed in seed_paths:
        for paired in _pair_candidates(seed):
            if paired == seed or paired not in indexed:
                continue
            out[paired].append(
                RankingReason(
                    signal="test_pair",
                    detail=f"test/source pair of {seed}",
                    weight=0.5,
                )
            )
    return out


def score_recent_git_changes(
    workspace: WorkspaceHandle,
    index: RepoIndex,
    *,
    commits: int = 5,
    weight: float = 0.2,
) -> dict[str, list[RankingReason]]:
    """Files modified in the most recent commits — soft hint that they're hot."""
    indexed = {f.path for f in index.files}
    result = workspace.run_command(
        f"git log --name-only --pretty=format: -n {commits}",
        approved=True,
        timeout=30,
    )
    if not result.ok:
        return {}
    out: dict[str, list[RankingReason]] = defaultdict(list)
    seen: set[str] = set()
    for line in result.stdout.splitlines():
        path = line.strip()
        if not path or path in seen:
            continue
        seen.add(path)
        if path in indexed:
            out[path].append(
                RankingReason(
                    signal="git_recent",
                    detail=f"modified in last {commits} commits",
                    weight=weight,
                )
            )
    return out


# ----- helpers ----------------------------------------------------------


def _best_match(raw: str, index: RepoIndex) -> str | None:
    """Resolve a log-derived path to an indexed workspace path.

    Tries exact match first, then suffix match (the log may give an absolute
    or differently-rooted path). Returns the shortest suffix-matching index
    path so `src/foo.py` is preferred over `tests/fixtures/foo.py` for `foo.py`.
    """
    if index.has(raw):
        return raw
    candidates = [f.path for f in index.files if f.path.endswith("/" + raw) or f.path == raw]
    if candidates:
        return min(candidates, key=len)
    # last-resort: basename match
    basename = PurePosixPath(raw).name
    candidates = [f.path for f in index.files if PurePosixPath(f.path).name == basename]
    if candidates:
        return min(candidates, key=len)
    return None


def _pair_candidates(path: str) -> list[str]:
    """Given a test path, propose source paths (and vice versa)."""
    p = PurePosixPath(path)
    stem = p.stem
    suffix = p.suffix
    parent = str(p.parent)

    out: list[str] = []
    if stem.startswith("test_"):
        bare = stem[len("test_"):]
        out.extend(
            [
                f"{parent}/{bare}{suffix}",
                f"src/{bare}{suffix}",
                f"src/{parent.replace('tests/', '').replace('tests', '')}/{bare}{suffix}".replace(
                    "//", "/"
                ),
            ]
        )
    elif stem.endswith(".test"):
        bare = stem[: -len(".test")]
        out.extend([f"{parent}/{bare}{suffix}", f"src/{bare}{suffix}"])
    else:
        out.extend(
            [
                f"{parent}/test_{stem}{suffix}",
                f"tests/test_{stem}{suffix}",
                f"tests/{parent.replace('src/', '')}/test_{stem}{suffix}",
                f"{parent}/{stem}.test{suffix}",
            ]
        )
    return out


def _ripgrep_files(
    workspace: WorkspaceHandle, keyword: str, limit: int
) -> list[str]:
    """Run ripgrep for an exact-word match and return matching file paths."""
    cmd = (
        f"rg --files-with-matches --no-messages -w -- "
        f"{shlex.quote(keyword)} | head -n {limit}"
    )
    try:
        result = workspace.run_command(cmd, approved=True, timeout=30)
    except Exception as exc:  # noqa: BLE001
        log.debug("ripgrep failed for %r: %s", keyword, exc)
        return []
    if not result.ok and result.exit_code not in (0, 1):  # 1 = no matches, fine
        return []
    out: list[str] = []
    for line in result.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("./"):
            line = line[2:]
        out.append(line)
    return out
