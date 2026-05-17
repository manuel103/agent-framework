from __future__ import annotations

import ast
import json
import logging
import re
import shlex
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from file_intelligence.models import FileRecord, Language, RepoIndex

if TYPE_CHECKING:
    from workspace_runtime.workspace import WorkspaceHandle

log = logging.getLogger(__name__)

_LANGUAGE_BY_EXT: dict[str, Language] = {
    ".py": Language.PYTHON,
    ".js": Language.JAVASCRIPT,
    ".mjs": Language.JAVASCRIPT,
    ".cjs": Language.JAVASCRIPT,
    ".jsx": Language.JAVASCRIPT,
    ".ts": Language.TYPESCRIPT,
    ".tsx": Language.TYPESCRIPT,
}

_DEFAULT_EXCLUDES = (
    "./.git",
    "./node_modules",
    "./.venv",
    "./venv",
    "./__pycache__",
    "./dist",
    "./build",
    "./.next",
    "./.pytest_cache",
    "./.ruff_cache",
    "./.mypy_cache",
)

_DEFAULT_MAX_FILE_BYTES = 1_000_000  # 1 MB — skip very large files (generated, vendored, etc.)
_DEFAULT_MAX_FILES = 2000

# Regex for JS/TS imports. Catches:
#   import X from "..."
#   import { X } from "..."
#   import "..."
#   const X = require("...")
_JS_IMPORT_RE = re.compile(
    r"""(?x)
    (?:
        ^\s*import \s [^"';]*? from \s* ['"](?P<from1>[^'"]+)['"]
        | ^\s*import \s* ['"](?P<from2>[^'"]+)['"]
        | (?:\b require) \s* \( \s* ['"](?P<from3>[^'"]+)['"] \s* \)
    )
    """,
    re.MULTILINE,
)


class RepoIndexer:
    """Walk a workspace and produce a RepoIndex.

    Strategy:
      1. One `find` call enumerates source files (fast — single Docker exec).
      2. For each file, read its content via the workspace's binary-safe API.
      3. Parse imports per language (stdlib `ast` for Python; regex for JS/TS).
      4. Resolve raw import strings to workspace-relative paths where possible.

    For repos > `max_files` files, we sample by depth (shallow first). This
    is heuristic — Phase 4 prioritizes correctness on small/medium repos.
    """

    def __init__(
        self,
        *,
        excludes: tuple[str, ...] = _DEFAULT_EXCLUDES,
        max_file_bytes: int = _DEFAULT_MAX_FILE_BYTES,
        max_files: int = _DEFAULT_MAX_FILES,
    ) -> None:
        self._excludes = excludes
        self._max_file_bytes = max_file_bytes
        self._max_files = max_files

    def index(self, workspace: WorkspaceHandle) -> RepoIndex:
        paths = self._enumerate(workspace)
        log.info("indexer: %d source files found", len(paths))
        if len(paths) > self._max_files:
            log.warning(
                "indexer: truncating to %d files (repo has %d)",
                self._max_files,
                len(paths),
            )
            paths = paths[: self._max_files]

        records: list[FileRecord] = []
        for path in paths:
            record = self._index_one(workspace, path)
            if record is not None:
                records.append(record)

        path_set = {r.path for r in records}
        self._resolve_imports(records, path_set)

        import_graph = {r.path: list(r.imports) for r in records}
        reverse: dict[str, list[str]] = {p: [] for p in path_set}
        for src, targets in import_graph.items():
            for tgt in targets:
                if tgt in reverse:
                    reverse[tgt].append(src)

        return RepoIndex(
            files=records,
            import_graph=import_graph,
            reverse_import_graph=reverse,
        )

    # ----- enumeration ---------------------------------------------------

    def _enumerate(self, workspace: WorkspaceHandle) -> list[str]:
        prune_clauses = " -o ".join(
            f"-path {shlex.quote(p)}" for p in self._excludes
        )
        exts = " -o ".join(f"-name '*{ext}'" for ext in _LANGUAGE_BY_EXT)
        # find . \( -path ./.git -o ... \) -prune -o \( -name '*.py' -o ... \) -type f -print
        cmd = (
            f"find . \\( {prune_clauses} \\) -prune -o "
            f"\\( {exts} \\) -type f -print"
        )
        result = workspace.run_command(cmd, approved=True, timeout=60)
        if not result.ok:
            log.warning("indexer: find failed: %s", result.stderr.strip())
            return []
        paths: list[str] = []
        for line in result.stdout.splitlines():
            line = line.strip()
            if not line or line == ".":
                continue
            # Strip leading "./" produced by find
            if line.startswith("./"):
                line = line[2:]
            paths.append(line)
        paths.sort()
        return paths

    def _index_one(
        self, workspace: WorkspaceHandle, path: str
    ) -> FileRecord | None:
        language = _detect_language(path)
        try:
            content_bytes = workspace.read_file(path)
        except Exception as exc:  # noqa: BLE001
            log.debug("indexer: skipping unreadable %s: %s", path, exc)
            return None

        size = len(content_bytes)
        if size > self._max_file_bytes:
            log.debug("indexer: skipping %s (%d bytes > max)", path, size)
            return FileRecord(path=path, language=language, size_bytes=size)

        try:
            content = content_bytes.decode("utf-8")
        except UnicodeDecodeError:
            log.debug("indexer: %s not utf-8", path)
            return FileRecord(path=path, language=language, size_bytes=size)

        if language == Language.PYTHON:
            raw_imports = _python_imports(content)
        elif language in (Language.JAVASCRIPT, Language.TYPESCRIPT):
            raw_imports = _js_imports(content)
        else:
            raw_imports = []

        return FileRecord(
            path=path,
            language=language,
            size_bytes=size,
            raw_import_targets=raw_imports,
        )

    # ----- import resolution --------------------------------------------

    def _resolve_imports(
        self,
        records: list[FileRecord],
        path_set: set[str],
    ) -> None:
        """Resolve raw import strings to workspace-relative file paths.

        Resolution is best-effort and language-aware:
          - Python: `a.b.c` -> `a/b/c.py` or `a/b/c/__init__.py`. Try multiple
            roots (workspace root and any first-level package dirs).
          - JS/TS: relative paths (`./foo`, `../bar`) resolved against the
            importing file's dir; bare specifiers (`react`, `lodash`) skipped.
        """
        py_roots = _python_search_roots(path_set)

        for record in records:
            resolved: list[str] = []
            for raw in record.raw_import_targets:
                hit = self._resolve_one(record, raw, path_set, py_roots)
                if hit is not None:
                    resolved.append(hit)
            record.imports = resolved

    def _resolve_one(
        self,
        record: FileRecord,
        raw: str,
        path_set: set[str],
        py_roots: list[str],
    ) -> str | None:
        if record.language == Language.PYTHON:
            return _resolve_python(raw, path_set, py_roots)
        if record.language in (Language.JAVASCRIPT, Language.TYPESCRIPT):
            return _resolve_js(record.path, raw, path_set)
        return None


# ----- language-specific helpers (module-level for testability) ----------


def _detect_language(path: str) -> Language:
    p = PurePosixPath(path)
    return _LANGUAGE_BY_EXT.get(p.suffix.lower(), Language.OTHER)


def _python_imports(source: str) -> list[str]:
    """Extract module names from Python source via the AST."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            # Skip relative imports without a module (e.g. `from . import x`)
            out.append(node.module)
    return out


def _js_imports(source: str) -> list[str]:
    matches = []
    for m in _JS_IMPORT_RE.finditer(source):
        spec = m.group("from1") or m.group("from2") or m.group("from3")
        if spec:
            matches.append(spec)
    return matches


def _python_search_roots(path_set: set[str]) -> list[str]:
    """Identify Python source roots so `a.b.c` resolves under `src/`, `app/`, etc."""
    roots: set[str] = {""}
    for p in path_set:
        if not p.endswith(".py"):
            continue
        parts = p.split("/")
        if len(parts) >= 2 and parts[0] in {"src", "app", "lib", "packages"}:
            roots.add(parts[0] + "/")
    return sorted(roots)


def _resolve_python(
    raw: str, path_set: set[str], py_roots: list[str]
) -> str | None:
    rel = raw.replace(".", "/")
    candidates = [
        f"{root}{rel}.py" for root in py_roots
    ] + [
        f"{root}{rel}/__init__.py" for root in py_roots
    ]
    for c in candidates:
        if c in path_set:
            return c
    return None


def _resolve_js(
    importer_path: str, raw: str, path_set: set[str]
) -> str | None:
    if not raw.startswith("."):
        return None  # bare specifier (npm pkg) — skip
    importer_dir = str(PurePosixPath(importer_path).parent)
    if importer_dir == ".":
        importer_dir = ""
    base = (
        f"{importer_dir}/{raw}" if importer_dir else raw
    )
    base = _normalize_relative(base)

    exts = [".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"]
    for ext in exts:
        c = f"{base}{ext}"
        if c in path_set:
            return c
    for ext in exts:
        c = f"{base}/index{ext}"
        if c in path_set:
            return c
    # If `raw` already has an extension, try as-is
    if base in path_set:
        return base
    return None


def _normalize_relative(path: str) -> str:
    parts: list[str] = []
    for segment in path.split("/"):
        if segment in ("", "."):
            continue
        if segment == "..":
            if parts:
                parts.pop()
            continue
        parts.append(segment)
    return "/".join(parts)


def index_to_json(index: RepoIndex) -> str:
    """For logging/debugging — emit a compact JSON representation."""
    return json.dumps(
        {
            "files": [
                {"path": f.path, "lang": f.language.value, "imports": f.imports}
                for f in index.files
            ]
        }
    )
