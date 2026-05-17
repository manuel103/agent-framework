from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any, Protocol

import anthropic

from ci_repair.models import (
    RepairAttempt,
    RepairResult,
    RepairStatus,
    TokenUsage,
)
from ci_repair.prompts import SYSTEM_PROMPT
from ci_repair.tools import TOOLS, ToolDispatcher
from workspace_runtime.workspace import WorkspaceHandle

log = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-opus-4-7"
DEFAULT_MAX_TOKENS = 32000
DEFAULT_MAX_ITERATIONS = 8
DEFAULT_EFFORT = "xhigh"


class _AnthropicLike(Protocol):
    """Minimal protocol so tests can inject a fake client."""

    @property
    def messages(self) -> Any: ...  # noqa: D401, ANN401


class RepairAgent:
    """Single-agent CI repair loop.

    The agent runs a manual tool-use loop (rather than the SDK's tool runner)
    because each iteration is a discrete "repair attempt" with its own
    structured result, and we cap iterations explicitly. The model decides
    when it believes the fix is ready by calling `submit_patch`; the harness
    runs the configured test command and either declares success or feeds the
    new failure back as a tool_result.
    """

    def __init__(
        self,
        *,
        client: _AnthropicLike | None = None,
        model: str = DEFAULT_MODEL,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        max_iterations: int = DEFAULT_MAX_ITERATIONS,
        effort: str = DEFAULT_EFFORT,
    ) -> None:
        self._client = client or anthropic.Anthropic()
        self._model = model
        self._max_tokens = max_tokens
        self._max_iterations = max_iterations
        self._effort = effort

    # ----- public API ----------------------------------------------------

    def repair(
        self,
        workspace: WorkspaceHandle,
        *,
        ci_log: str,
        test_command: str,
        user_task: str | None = None,
    ) -> RepairResult:
        dispatcher = ToolDispatcher(workspace)
        result = RepairResult(status=RepairStatus.FAILED)

        try:
            messages: list[dict[str, Any]] = [
                {
                    "role": "user",
                    "content": _initial_user_message(
                        workspace=workspace,
                        ci_log=ci_log,
                        test_command=test_command,
                        user_task=user_task,
                    ),
                }
            ]

            iteration = 0
            for iteration in range(1, self._max_iterations + 1):
                log.info(
                    "repair iteration %d / %d (workspace=%s)",
                    iteration,
                    self._max_iterations,
                    workspace.id,
                )
                response = self._call_model(messages)
                _record_usage(result, response)
                messages.append(
                    {"role": "assistant", "content": _content_to_param(response.content)}
                )

                tool_uses = [b for b in response.content if b.type == "tool_use"]
                if not tool_uses:
                    log.info(
                        "model produced no tool calls on iteration %d (stop=%s); ending",
                        iteration,
                        response.stop_reason,
                    )
                    break

                tool_results: list[dict[str, Any]] = []
                submitted_this_turn = False

                for block in tool_uses:
                    if block.name == "submit_patch":
                        submitted_this_turn = True
                        diagnosis = (block.input or {}).get("diagnosis", "")
                        fix_summary = (block.input or {}).get("fix_summary", "")
                        validation = self._run_validation(workspace, test_command)
                        attempt = RepairAttempt(
                            iteration=iteration,
                            diagnosis=diagnosis,
                            fix_summary=fix_summary,
                            validation_passed=validation["exit_code"] == 0,
                            validation_exit_code=validation["exit_code"],
                            validation_stdout=validation["stdout"],
                            validation_stderr=validation["stderr"],
                        )
                        result.attempts.append(attempt)

                        if attempt.validation_passed:
                            tool_results.append(
                                _tool_result(
                                    block.id,
                                    "Validation passed: all tests succeed. Patch accepted.",
                                )
                            )
                            result.status = RepairStatus.SUCCESS
                            result.final_diagnosis = diagnosis
                            result.final_fix_summary = fix_summary
                        else:
                            tool_results.append(
                                _tool_result(
                                    block.id,
                                    _format_validation_failure(validation),
                                    is_error=True,
                                )
                            )
                    else:
                        outcome = dispatcher.dispatch(block.name, block.input or {})
                        tool_results.append(
                            _tool_result(block.id, outcome.content, outcome.is_error)
                        )

                messages.append({"role": "user", "content": tool_results})

                if submitted_this_turn and result.status == RepairStatus.SUCCESS:
                    break

            if result.status != RepairStatus.SUCCESS:
                if iteration >= self._max_iterations:
                    result.status = RepairStatus.MAX_ITERATIONS_REACHED
                else:
                    result.status = RepairStatus.FAILED

            try:
                result.diff = workspace.get_diff()
            except Exception as exc:  # noqa: BLE001
                log.warning("failed to capture diff: %s", exc)

        except anthropic.APIError as exc:
            log.exception("Anthropic API error during repair")
            result.status = RepairStatus.ERROR
            result.error_message = f"API error: {exc}"
        except Exception as exc:  # noqa: BLE001
            log.exception("unexpected error during repair")
            result.status = RepairStatus.ERROR
            result.error_message = f"{type(exc).__name__}: {exc}"

        result.completed_at = datetime.now(UTC)
        return result

    # ----- internals -----------------------------------------------------

    def _call_model(self, messages: list[dict[str, Any]]):
        with self._client.messages.stream(
            model=self._model,
            max_tokens=self._max_tokens,
            system=[
                {
                    "type": "text",
                    "text": SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            tools=TOOLS,
            thinking={"type": "adaptive", "display": "summarized"},
            output_config={"effort": self._effort},
            messages=messages,
        ) as stream:
            return stream.get_final_message()

    def _run_validation(
        self,
        workspace: WorkspaceHandle,
        test_command: str,
    ) -> dict[str, Any]:
        """Run the configured test command as the validation step.

        Uses approved=True because the test command was set by the operator,
        not the model. The model can also `run_command(test_command)` itself
        via the safety allowlist; this method is the trusted validation gate.
        """
        result = workspace.run_command(test_command, approved=True, timeout=600.0)
        return {
            "exit_code": result.exit_code,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "duration_ms": result.duration_ms,
            "truncated": result.truncated,
        }


# ----- helpers -----------------------------------------------------------


def _initial_user_message(
    *,
    workspace: WorkspaceHandle,
    ci_log: str,
    test_command: str,
    user_task: str | None,
) -> str:
    sections = [
        "## Repository",
        f"- Workspace root: `{workspace.workdir}`",
        f"- Branch: `{workspace.model.branch}`",
        f"- Base commit: `{workspace.model.base_commit}`",
        "",
        "## Validation command",
        f"`{test_command}`",
        "",
        "This is the command the harness will run when you call `submit_patch`. "
        "The repair succeeds when this command exits 0.",
        "",
        "## Failing CI output",
        "```",
        ci_log.strip(),
        "```",
    ]
    if user_task:
        sections.extend(["", "## Operator note", user_task.strip()])
    sections.extend(
        [
            "",
            "Diagnose the failure, edit the source to fix it, then call "
            "`submit_patch` with your diagnosis and fix summary.",
        ]
    )
    return "\n".join(sections)


def _content_to_param(content) -> list[dict[str, Any]]:
    """Convert response content blocks to the param shape for the next turn.

    The SDK accepts the raw block objects, but converting to dicts makes the
    structure explicit and easier to inspect in tests/logs.
    """
    out: list[dict[str, Any]] = []
    for block in content:
        if block.type == "text":
            out.append({"type": "text", "text": block.text})
        elif block.type == "thinking":
            entry: dict[str, Any] = {"type": "thinking", "thinking": block.thinking}
            signature = getattr(block, "signature", None)
            if signature:
                entry["signature"] = signature
            out.append(entry)
        elif block.type == "tool_use":
            out.append(
                {
                    "type": "tool_use",
                    "id": block.id,
                    "name": block.name,
                    "input": block.input,
                }
            )
    return out


def _tool_result(
    tool_use_id: str,
    content: str,
    is_error: bool = False,
) -> dict[str, Any]:
    block: dict[str, Any] = {
        "type": "tool_result",
        "tool_use_id": tool_use_id,
        "content": content,
    }
    if is_error:
        block["is_error"] = True
    return block


def _format_validation_failure(validation: dict[str, Any]) -> str:
    return (
        f"Validation FAILED (exit_code={validation['exit_code']}). "
        f"Tests still do not pass. Review the output and try again.\n\n"
        f"---- stdout ----\n{validation['stdout']}\n"
        f"---- stderr ----\n{validation['stderr']}"
    )


def _record_usage(result: RepairResult, response) -> None:
    usage = getattr(response, "usage", None)
    if not usage:
        return
    delta = TokenUsage(
        input_tokens=getattr(usage, "input_tokens", 0) or 0,
        output_tokens=getattr(usage, "output_tokens", 0) or 0,
        cache_creation_input_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
        cache_read_input_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
    )
    result.usage.add(delta)
