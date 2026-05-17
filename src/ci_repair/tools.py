from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

from workspace_runtime import CommandDeniedError, WorkspaceRuntimeError
from workspace_runtime.workspace import WorkspaceHandle

log = logging.getLogger(__name__)

_MAX_FILE_READ_BYTES = 200_000
_MAX_LIST_ENTRIES = 500
_COMMAND_TIMEOUT_SECS = 300.0


TOOLS: list[dict[str, Any]] = [
    {
        "name": "read_file",
        "description": (
            "Read the contents of a file in the workspace. Path is relative to "
            "the workspace root. Returns the file contents as a string. Files "
            "larger than ~200KB are truncated."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Relative path to the file from the workspace root.",
                }
            },
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": (
            "Write content to a file in the workspace, replacing any existing "
            "contents. Always read the file first if it exists. Path is relative "
            "to the workspace root."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Relative path to the file from the workspace root.",
                },
                "content": {
                    "type": "string",
                    "description": "Full file content to write.",
                },
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "list_directory",
        "description": (
            "List entries in a directory. Path is relative to the workspace "
            "root; defaults to the root itself."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Relative directory path. Empty/omitted means workspace root.",
                    "default": "",
                }
            },
        },
    },
    {
        "name": "run_command",
        "description": (
            "Run a shell command in the workspace root. Commands are filtered "
            "by an allowlist — test runners, linters, type checkers, grep/rg, "
            "ls, cat, and read-only git commands are allowed. Returns a JSON "
            "object with exit_code, stdout, stderr, and duration_ms. Stdout "
            "and stderr are each capped at ~256KB."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "Shell command to run, e.g. 'pytest tests/foo.py'.",
                }
            },
            "required": ["command"],
        },
    },
    {
        "name": "submit_patch",
        "description": (
            "Declare that you believe the fix is complete. The harness will "
            "run the configured test command to validate. If the tests pass, "
            "the run succeeds. If they fail, you'll receive the new output "
            "and may iterate."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "diagnosis": {
                    "type": "string",
                    "description": "Concrete description of the root cause.",
                },
                "fix_summary": {
                    "type": "string",
                    "description": "One paragraph describing what you changed.",
                },
            },
            "required": ["diagnosis", "fix_summary"],
        },
    },
]


@dataclass
class ToolOutcome:
    content: str
    is_error: bool = False


class ToolDispatcher:
    """Maps Claude tool calls to operations on a WorkspaceHandle."""

    def __init__(self, workspace: WorkspaceHandle) -> None:
        self._ws = workspace

    def dispatch(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        try:
            handler = getattr(self, f"_handle_{name}", None)
            if handler is None:
                return ToolOutcome(
                    content=f"Unknown tool: {name!r}",
                    is_error=True,
                )
            return handler(arguments)
        except Exception as exc:  # noqa: BLE001 — surface to the model
            log.exception("tool %s raised", name)
            return ToolOutcome(content=f"Tool error: {exc}", is_error=True)

    # ----- handlers ------------------------------------------------------

    def _handle_read_file(self, args: dict[str, Any]) -> ToolOutcome:
        path = _require_str(args, "path")
        try:
            content = self._ws.read_file(path)
        except FileNotFoundError:
            return ToolOutcome(content=f"File not found: {path}", is_error=True)
        except IsADirectoryError:
            return ToolOutcome(content=f"{path} is a directory", is_error=True)
        except PermissionError as exc:
            return ToolOutcome(content=str(exc), is_error=True)

        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            return ToolOutcome(
                content=f"File {path} is not valid UTF-8 ({len(content)} bytes)",
                is_error=True,
            )

        truncated = False
        if len(text) > _MAX_FILE_READ_BYTES:
            text = text[:_MAX_FILE_READ_BYTES]
            truncated = True

        body = text
        if truncated:
            body += f"\n\n... [truncated at {_MAX_FILE_READ_BYTES} bytes]"
        return ToolOutcome(content=body)

    def _handle_write_file(self, args: dict[str, Any]) -> ToolOutcome:
        path = _require_str(args, "path")
        content = _require_str(args, "content")
        try:
            self._ws.write_file(path, content)
        except PermissionError as exc:
            return ToolOutcome(content=str(exc), is_error=True)
        return ToolOutcome(content=f"Wrote {len(content)} bytes to {path}")

    def _handle_list_directory(self, args: dict[str, Any]) -> ToolOutcome:
        path = args.get("path", "") or ""
        target = path or "."
        result = self._ws.run_command(
            f"ls -la {_shell_quote(target)}",
            timeout=30,
            approved=True,
        )
        if not result.ok:
            return ToolOutcome(
                content=f"ls failed: {result.stderr.strip()}", is_error=True
            )
        lines = result.stdout.splitlines()
        if len(lines) > _MAX_LIST_ENTRIES:
            lines = lines[:_MAX_LIST_ENTRIES] + ["... [truncated]"]
        return ToolOutcome(content="\n".join(lines))

    def _handle_run_command(self, args: dict[str, Any]) -> ToolOutcome:
        command = _require_str(args, "command")
        try:
            result = self._ws.run_command(command, timeout=_COMMAND_TIMEOUT_SECS)
        except CommandDeniedError as exc:
            return ToolOutcome(
                content=(
                    f"Command rejected by safety layer: {exc.reason}. "
                    "Use a command on the allowlist (test runners, linters, "
                    "grep/rg, ls, cat, read-only git)."
                ),
                is_error=True,
            )
        except WorkspaceRuntimeError as exc:
            return ToolOutcome(content=f"Workspace error: {exc}", is_error=True)

        return ToolOutcome(
            content=json.dumps(
                {
                    "exit_code": result.exit_code,
                    "duration_ms": result.duration_ms,
                    "stdout": result.stdout,
                    "stderr": result.stderr,
                    "truncated": result.truncated,
                },
                ensure_ascii=False,
            )
        )

    # submit_patch is handled directly in the agent loop, not here, because
    # the validation step needs access to the test command and to record the
    # result on the RepairResult. See agent.py.


def _require_str(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str):
        raise ValueError(f"argument {key!r} must be a string, got {type(value).__name__}")
    return value


def _shell_quote(value: str) -> str:
    import shlex

    return shlex.quote(value)
