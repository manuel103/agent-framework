from __future__ import annotations

import io
import logging
import shlex
import tarfile
import time
import uuid
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from workspace_runtime.exceptions import (
    CommandDeniedError,
    CommandTimeoutError,
    WorkspaceDestroyedError,
    WorkspaceNotReadyError,
)
from workspace_runtime.models import (
    CommandResult,
    CommandVerdict,
    Workspace,
    WorkspaceState,
)
from workspace_runtime.safety import CommandSafety

if TYPE_CHECKING:
    from docker.models.containers import Container

    from workspace_runtime.runtime import WorkspaceRuntime

log = logging.getLogger(__name__)

_STDOUT_LIMIT = 256 * 1024  # 256 KiB per stream


class WorkspaceHandle:
    """User-facing handle for a single ephemeral workspace.

    All operations are validated against the runtime's safety layer except
    for git plumbing the runtime itself invokes during setup/reset.
    """

    def __init__(
        self,
        runtime: WorkspaceRuntime,
        container: Container,
        model: Workspace,
        safety: CommandSafety,
    ) -> None:
        self._runtime = runtime
        self._container = container
        self._safety = safety
        self.model = model

    @property
    def id(self) -> str:
        return self.model.id

    @property
    def state(self) -> WorkspaceState:
        return self.model.state

    @property
    def workdir(self) -> str:
        return self.model.workdir

    # ----- lifecycle -----------------------------------------------------

    def _ensure_ready(self) -> None:
        if self.model.state == WorkspaceState.DESTROYED:
            raise WorkspaceDestroyedError(f"workspace {self.id} has been destroyed")
        if self.model.state != WorkspaceState.READY:
            raise WorkspaceNotReadyError(
                f"workspace {self.id} is in state {self.model.state.value}"
            )

    def destroy(self) -> None:
        if self.model.state == WorkspaceState.DESTROYED:
            return
        try:
            self._container.remove(force=True)
        except Exception:  # noqa: BLE001 — best-effort cleanup
            log.exception("failed to remove container for workspace %s", self.id)
        self.model.state = WorkspaceState.DESTROYED

    def __enter__(self) -> WorkspaceHandle:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.destroy()

    # ----- command execution ---------------------------------------------

    def run_command(
        self,
        command: str | list[str],
        *,
        approved: bool = False,
        timeout: float = 300.0,
        workdir: str | None = None,
        env: dict[str, str] | None = None,
    ) -> CommandResult:
        self._ensure_ready()
        normalized = CommandSafety.normalize(command)
        decision = self._safety.evaluate(normalized)
        if decision.verdict == CommandVerdict.DENIED:
            raise CommandDeniedError(normalized, decision.reason or "denied")
        if decision.verdict == CommandVerdict.REQUIRES_APPROVAL and not approved:
            raise CommandDeniedError(
                normalized,
                decision.reason or "requires explicit approval (pass approved=True)",
            )

        return self._exec(normalized, timeout=timeout, workdir=workdir, env=env)

    def _exec(
        self,
        command: str,
        *,
        timeout: float,
        workdir: str | None,
        env: dict[str, str] | None,
    ) -> CommandResult:
        """Run a command inside the container without safety checks.

        Intended for runtime-internal use (clone, reset). External callers
        should go through `run_command`.
        """
        client = self._container.client
        exec_create = client.api.exec_create(
            self._container.id,
            cmd=["/bin/bash", "-lc", command],
            workdir=workdir or self.model.workdir,
            environment=env or {},
            stdout=True,
            stderr=True,
        )
        exec_id = exec_create["Id"]
        started = time.monotonic()
        stream = client.api.exec_start(exec_id, stream=True, demux=True)
        stdout_chunks: list[bytes] = []
        stderr_chunks: list[bytes] = []
        stdout_size = 0
        stderr_size = 0
        truncated = False

        try:
            for out, err in stream:
                if time.monotonic() - started > timeout:
                    raise CommandTimeoutError(command, timeout)
                if out:
                    if stdout_size < _STDOUT_LIMIT:
                        stdout_chunks.append(out)
                        stdout_size += len(out)
                    else:
                        truncated = True
                if err:
                    if stderr_size < _STDOUT_LIMIT:
                        stderr_chunks.append(err)
                        stderr_size += len(err)
                    else:
                        truncated = True
        except CommandTimeoutError:
            raise
        finally:
            inspect = client.api.exec_inspect(exec_id)

        exit_code = inspect.get("ExitCode")
        if exit_code is None:
            exit_code = -1
        duration_ms = int((time.monotonic() - started) * 1000)

        return CommandResult(
            command=command,
            exit_code=exit_code,
            stdout=_decode(stdout_chunks),
            stderr=_decode(stderr_chunks),
            duration_ms=duration_ms,
            truncated=truncated,
        )

    # ----- file I/O ------------------------------------------------------

    def read_file(self, path: str) -> bytes:
        self._ensure_ready()
        abs_path = self._resolve(path)
        bits, _stat = self._container.get_archive(abs_path)
        buf = io.BytesIO(b"".join(bits))
        with tarfile.open(fileobj=buf, mode="r:") as tar:
            members = tar.getmembers()
            if not members:
                raise FileNotFoundError(path)
            member = members[0]
            if not member.isfile():
                raise IsADirectoryError(path)
            extracted = tar.extractfile(member)
            if extracted is None:
                raise FileNotFoundError(path)
            return extracted.read()

    def write_file(self, path: str, content: bytes | str) -> None:
        self._ensure_ready()
        if isinstance(content, str):
            content = content.encode("utf-8")
        abs_path = self._resolve(path)
        posix = PurePosixPath(abs_path)
        parent = str(posix.parent)
        name = posix.name

        # Ensure parent exists. mkdir is benign and not on the denylist.
        self._exec(f"mkdir -p {shlex.quote(parent)}", timeout=10, workdir="/", env=None)

        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:") as tar:
            info = tarfile.TarInfo(name=name)
            info.size = len(content)
            info.mode = 0o644
            # mtime is integer-resolution; bump by +2s so any bytecode cache
            # written from a prior read of this file is invalidated even when
            # the read and write happen in the same wall-clock second.
            info.mtime = int(time.time()) + 2
            tar.addfile(info, io.BytesIO(content))
        buf.seek(0)
        ok = self._container.put_archive(parent, buf.read())
        if not ok:
            raise OSError(f"failed to write {path} inside workspace {self.id}")

    # ----- git helpers ---------------------------------------------------

    def get_diff(self) -> str:
        self._ensure_ready()
        # `git add -N` so untracked files appear in `git diff`. Safe and reversible.
        self._exec("git add -N .", timeout=30, workdir=None, env=None)
        result = self._exec(
            "git diff --no-color",
            timeout=60,
            workdir=None,
            env=None,
        )
        if result.exit_code != 0:
            raise RuntimeError(f"git diff failed: {result.stderr}")
        return result.stdout

    def create_branch(self, branch: str) -> None:
        self._ensure_ready()
        result = self._exec(
            f"git checkout -b {shlex.quote(branch)}",
            timeout=30,
            workdir=None,
            env=None,
        )
        if result.exit_code != 0:
            raise RuntimeError(f"failed to create branch {branch!r}: {result.stderr}")

    def reset(self) -> None:
        """Restore the workspace to the snapshot taken right after clone."""
        self._ensure_ready()
        if not self.model.base_commit:
            raise RuntimeError(f"workspace {self.id} has no base commit recorded")
        commit = self.model.base_commit
        for cmd in (
            f"git reset --hard {shlex.quote(commit)}",
            "git clean -fdx",
        ):
            result = self._exec(cmd, timeout=60, workdir=None, env=None)
            if result.exit_code != 0:
                raise RuntimeError(f"reset failed at {cmd!r}: {result.stderr}")

    # ----- internals -----------------------------------------------------

    def _resolve(self, path: str) -> str:
        candidate = PurePosixPath(path)
        if not candidate.is_absolute():
            candidate = PurePosixPath(self.model.workdir) / candidate
        resolved = PurePosixPath(_normalize(str(candidate)))
        workdir = PurePosixPath(self.model.workdir)
        try:
            resolved.relative_to(workdir)
        except ValueError as exc:
            raise PermissionError(
                f"path {path!r} escapes workspace root {self.model.workdir!r}"
            ) from exc
        return str(resolved)


def _normalize(path: str) -> str:
    parts: list[str] = []
    for segment in PurePosixPath(path).parts:
        if segment == "..":
            if len(parts) > 1:  # don't pop past root
                parts.pop()
        elif segment not in (".", ""):
            parts.append(segment)
    if path.startswith("/"):
        return "/" + "/".join(p for p in parts if p != "/")
    return "/".join(parts)


def _decode(chunks: list[bytes]) -> str:
    if not chunks:
        return ""
    return b"".join(chunks).decode("utf-8", errors="replace")


def make_workspace_id() -> str:
    return uuid.uuid4().hex[:16]
