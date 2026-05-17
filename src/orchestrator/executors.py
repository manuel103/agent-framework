"""Workflow executors that wire the specialized agents into a DAG.

Each executor is a thin glue layer: it takes a typed message in, calls one
agent (or runs the validation command), and emits the next typed message.
The agents in `ci_agents/` know nothing about agent_framework.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Literal

from agent_framework import Executor, WorkflowContext, handler

from ci_agents.code_writer import CodeWriterAgent
from ci_agents.debugger import DebuggerAgent
from ci_agents.documentation import DocumentationAgent
from ci_agents.models import FileOperation
from ci_agents.planner import PlannerAgent
from ci_agents.security_auditor import SecurityAuditorAgent
from ci_repair.models import RepairStatus, TokenUsage
from file_intelligence.indexer import RepoIndexer
from file_intelligence.ranker import FileRanker
from orchestrator.models import (
    AttemptContext,
    AuditedAttempt,
    PatchedAttempt,
    PipelineInputs,
    PipelineResult,
    PlanContext,
    ValidatedAttempt,
)

if TYPE_CHECKING:
    from workspace_runtime.workspace import WorkspaceHandle

log = logging.getLogger(__name__)


# ----- IndexExecutor ----------------------------------------------------


class IndexExecutor(Executor):
    """Entry point: index the repo and rank files by relevance.

    Runs once per pipeline run. Retries reuse the same ranking — the
    retry-specific failure context flows separately via `prior_failures`.
    """

    def __init__(
        self,
        workspace: WorkspaceHandle,
        *,
        indexer: RepoIndexer | None = None,
        ranker: FileRanker | None = None,
        executor_id: str = "index",
    ) -> None:
        super().__init__(id=executor_id)
        self._workspace = workspace
        self._indexer = indexer or RepoIndexer()
        self._ranker = ranker or FileRanker()

    @handler
    async def index_and_rank(
        self,
        inputs: PipelineInputs,
        ctx: WorkflowContext[PlanContext, PipelineResult],
    ) -> None:
        log.info("index: building repo index")
        try:
            index = self._indexer.index(self._workspace)
        except Exception as exc:  # noqa: BLE001
            log.exception("index: indexer failed")
            await ctx.yield_output(
                PipelineResult(status=RepairStatus.ERROR, error=f"indexer: {exc}")
            )
            return

        # The ranker keys off "signal text" — file path mentions, keywords,
        # stack-trace lines. CI repair passes the failing log; feature
        # implementation passes the spec (path-references + keywords still
        # apply, stack-trace extraction will just return []).
        signal_text = inputs.ci_log or inputs.feature_spec or ""
        try:
            ranking = self._ranker.rank(
                index=index, ci_log=signal_text, workspace=self._workspace
            )
        except Exception as exc:  # noqa: BLE001
            log.exception("index: ranker failed")
            await ctx.yield_output(
                PipelineResult(status=RepairStatus.ERROR, error=f"ranker: {exc}")
            )
            return

        log.info(
            "index: %d files indexed, %d ranked, top=%s",
            len(index.files),
            len(ranking.files),
            ranking.top_paths(3),
        )
        await ctx.send_message(
            PlanContext(inputs=inputs, ranking=ranking, attempt_number=1)
        )


# ----- DebugExecutor ----------------------------------------------------


class DebugExecutor(Executor):
    """LLM call: produce a structured Diagnosis from the failure + ranked files."""

    def __init__(
        self,
        debugger: DebuggerAgent,
        workspace: WorkspaceHandle,
        *,
        usage_sink: TokenUsage,
        executor_id: str = "debug",
    ) -> None:
        super().__init__(id=executor_id)
        self._debugger = debugger
        self._workspace = workspace
        self._usage = usage_sink

    @handler
    async def diagnose(
        self,
        plan: PlanContext,
        ctx: WorkflowContext[AttemptContext, PipelineResult],
    ) -> None:
        log.info(
            "debug: attempt %d, prior_failures=%d",
            plan.attempt_number,
            len(plan.prior_failures),
        )
        try:
            diagnosis = self._debugger.diagnose(
                workspace=self._workspace,
                ci_log=plan.inputs.ci_log,
                test_command=plan.inputs.test_command,
                ranking=plan.ranking,
                prior_failures=plan.prior_failures,
                user_task=plan.inputs.user_task,
                usage_sink=self._usage,
            )
        except Exception as exc:  # noqa: BLE001
            log.exception("debug: debugger failed")
            await ctx.yield_output(
                PipelineResult(
                    status=RepairStatus.ERROR,
                    error=f"debugger: {exc}",
                    usage=self._usage,
                )
            )
            return

        log.info(
            "debug: hypothesis=%r confidence=%.2f files=%s",
            diagnosis.root_cause_hypothesis,
            diagnosis.confidence,
            diagnosis.files_to_modify,
        )
        await ctx.send_message(AttemptContext(plan=plan, diagnosis=diagnosis))


# ----- PlanExecutor (feature implementation) ----------------------------


class PlanExecutor(Executor):
    """Feature-mode counterpart to DebugExecutor.

    Calls `PlannerAgent.plan` with the feature spec instead of a CI log.
    Emits the same `AttemptContext` (carrying a `Diagnosis`) so the
    downstream pipeline — Patch / Validate / Audit / Doc / Router — is
    unchanged. The `Diagnosis` fields are reinterpreted as a plan (see
    `PlannerAgent` docstring).
    """

    def __init__(
        self,
        planner: PlannerAgent,
        workspace: WorkspaceHandle,
        *,
        usage_sink: TokenUsage,
        executor_id: str = "plan",
    ) -> None:
        super().__init__(id=executor_id)
        self._planner = planner
        self._workspace = workspace
        self._usage = usage_sink

    @handler
    async def plan_feature(
        self,
        plan: PlanContext,
        ctx: WorkflowContext[AttemptContext, PipelineResult],
    ) -> None:
        log.info(
            "plan: attempt %d, prior_failures=%d",
            plan.attempt_number,
            len(plan.prior_failures),
        )
        feature_spec = plan.inputs.feature_spec or ""
        try:
            diagnosis = self._planner.plan(
                workspace=self._workspace,
                feature_spec=feature_spec,
                test_command=plan.inputs.test_command,
                ranking=plan.ranking,
                prior_failures=plan.prior_failures,
                user_task=plan.inputs.user_task,
                usage_sink=self._usage,
            )
        except Exception as exc:  # noqa: BLE001
            log.exception("plan: planner failed")
            await ctx.yield_output(
                PipelineResult(
                    status=RepairStatus.ERROR,
                    error=f"planner: {exc}",
                    usage=self._usage,
                )
            )
            return

        log.info(
            "plan: goal=%r confidence=%.2f files=%s",
            diagnosis.root_cause_hypothesis,
            diagnosis.confidence,
            diagnosis.files_to_modify,
        )
        await ctx.send_message(AttemptContext(plan=plan, diagnosis=diagnosis))


# ----- PatchExecutor ----------------------------------------------------


class PatchExecutor(Executor):
    """LLM call: produce a Patch from the Diagnosis, then apply to the workspace.

    Applying is done here, not by the CodeWriterAgent, so the agent stays
    a pure function and the executor owns workspace side effects.
    """

    def __init__(
        self,
        code_writer: CodeWriterAgent,
        workspace: WorkspaceHandle,
        *,
        usage_sink: TokenUsage,
        reset_between_attempts: bool = True,
        executor_id: str = "patch",
        intent_kind: Literal["ci_repair", "feature_implementation"] = "ci_repair",
    ) -> None:
        super().__init__(id=executor_id)
        self._code_writer = code_writer
        self._workspace = workspace
        self._usage = usage_sink
        self._reset_between_attempts = reset_between_attempts
        self._intent_kind = intent_kind

    @handler
    async def patch(
        self,
        attempt: AttemptContext,
        ctx: WorkflowContext[PatchedAttempt, PipelineResult],
    ) -> None:
        # On retry, reset the workspace so each attempt starts from the same
        # base commit. Otherwise prior failed edits accumulate.
        if attempt.attempt_number > 1 and self._reset_between_attempts:
            log.info("patch: resetting workspace before attempt %d", attempt.attempt_number)
            try:
                self._workspace.reset()
            except Exception as exc:  # noqa: BLE001
                log.exception("patch: reset failed")
                await ctx.yield_output(
                    PipelineResult(
                        status=RepairStatus.ERROR,
                        error=f"workspace reset: {exc}",
                        usage=self._usage,
                    )
                )
                return

        log.info("patch: writing patch for attempt %d", attempt.attempt_number)
        try:
            patch_obj = self._code_writer.write_patch(
                workspace=self._workspace,
                diagnosis=attempt.diagnosis,
                user_task=attempt.inputs.user_task,
                usage_sink=self._usage,
                intent_kind=self._intent_kind,
            )
        except Exception as exc:  # noqa: BLE001
            log.exception("patch: code writer failed")
            await ctx.yield_output(
                PipelineResult(
                    status=RepairStatus.ERROR,
                    error=f"code_writer: {exc}",
                    diagnosis=attempt.diagnosis,
                    usage=self._usage,
                )
            )
            return

        _apply_patch(self._workspace, patch_obj)
        log.info(
            "patch: applied %d change(s), %d bytes total",
            len(patch_obj.changes),
            patch_obj.total_bytes(),
        )
        await ctx.send_message(PatchedAttempt(attempt=attempt, patch=patch_obj))


# ----- ValidateExecutor -------------------------------------------------


class ValidateExecutor(Executor):
    """Runs the configured test command and forwards the result."""

    def __init__(
        self,
        workspace: WorkspaceHandle,
        *,
        test_command: str,
        timeout: float = 600.0,
        executor_id: str = "validate",
    ) -> None:
        super().__init__(id=executor_id)
        self._workspace = workspace
        self._test_command = test_command
        self._timeout = timeout

    @handler
    async def validate(
        self,
        attempt: PatchedAttempt,
        ctx: WorkflowContext[ValidatedAttempt],
    ) -> None:
        log.info(
            "validate: running %r (attempt %d)",
            self._test_command,
            attempt.attempt_number,
        )
        result = self._workspace.run_command(
            self._test_command, approved=True, timeout=self._timeout
        )
        validated = ValidatedAttempt(
            patched=attempt,
            passed=result.exit_code == 0,
            exit_code=result.exit_code,
            stdout=result.stdout,
            stderr=result.stderr,
            duration_ms=result.duration_ms,
        )
        log.info(
            "validate: attempt=%d passed=%s exit=%d",
            attempt.attempt_number,
            validated.passed,
            validated.exit_code,
        )
        await ctx.send_message(validated)


# ----- RouterExecutor ---------------------------------------------------


class RouterExecutor(Executor):
    """Branches on the validation result.

    - passed              → send to AuditExecutor (then DocExecutor → yield)
    - failed, attempt < N → send PlanContext back to DebugExecutor (retry)
    - failed, attempt = N → yield failed PipelineResult (no audit/doc)
    """

    def __init__(
        self,
        *,
        max_attempts: int,
        usage_sink: TokenUsage,
        diff_provider,
        executor_id: str = "router",
    ) -> None:
        super().__init__(id=executor_id)
        self._max_attempts = max_attempts
        self._usage = usage_sink
        self._diff_provider = diff_provider
        self._history: list[ValidatedAttempt] = []

    @handler
    async def route(
        self,
        attempt: ValidatedAttempt,
        ctx: WorkflowContext[ValidatedAttempt | PlanContext, PipelineResult],
    ) -> None:
        self._history.append(attempt)

        if attempt.passed:
            log.info(
                "router: attempt %d passed — forwarding to audit", attempt.attempt_number
            )
            await ctx.send_message(attempt)
            return

        if attempt.attempt_number >= self._max_attempts:
            log.info(
                "router: attempt %d failed, max=%d — finalizing",
                attempt.attempt_number,
                self._max_attempts,
            )
            await ctx.yield_output(
                PipelineResult(
                    status=RepairStatus.MAX_ITERATIONS_REACHED,
                    diagnosis=attempt.diagnosis,
                    patch=attempt.patch,
                    attempts=list(self._history),
                    final_diff=_safe_diff(self._diff_provider),
                    usage=self._usage,
                )
            )
            return

        log.info(
            "router: attempt %d failed, queueing retry %d",
            attempt.attempt_number,
            attempt.attempt_number + 1,
        )
        prior_failures = list(attempt.plan.prior_failures)
        prior_failures.append(_summarize_failure(attempt))
        await ctx.send_message(
            PlanContext(
                inputs=attempt.inputs,
                ranking=attempt.plan.ranking,
                attempt_number=attempt.attempt_number + 1,
                prior_failures=prior_failures,
            )
        )


# ----- AuditExecutor ----------------------------------------------------


class AuditExecutor(Executor):
    """LLM call: inspect the diff for security risks before documenting."""

    def __init__(
        self,
        auditor: SecurityAuditorAgent,
        workspace: WorkspaceHandle,
        *,
        usage_sink: TokenUsage,
        executor_id: str = "audit",
    ) -> None:
        super().__init__(id=executor_id)
        self._auditor = auditor
        self._workspace = workspace
        self._usage = usage_sink

    @handler
    async def audit(
        self,
        attempt: ValidatedAttempt,
        ctx: WorkflowContext[AuditedAttempt, PipelineResult],
    ) -> None:
        try:
            diff = self._workspace.get_diff()
        except Exception as exc:  # noqa: BLE001
            log.exception("audit: failed to capture diff")
            await ctx.yield_output(
                PipelineResult(
                    status=RepairStatus.ERROR,
                    error=f"audit get_diff: {exc}",
                    usage=self._usage,
                )
            )
            return

        log.info("audit: inspecting %d-byte diff", len(diff))
        try:
            audit_result = self._auditor.audit(diff=diff, usage_sink=self._usage)
        except Exception as exc:  # noqa: BLE001
            log.exception("audit: auditor failed")
            await ctx.yield_output(
                PipelineResult(
                    status=RepairStatus.ERROR,
                    error=f"auditor: {exc}",
                    diagnosis=attempt.diagnosis,
                    patch=attempt.patch,
                    final_diff=diff,
                    usage=self._usage,
                )
            )
            return

        log.info(
            "audit: approved=%s risks=%d",
            audit_result.approved,
            len(audit_result.risks),
        )
        await ctx.send_message(AuditedAttempt(validated=attempt, audit=audit_result))


# ----- DocExecutor ------------------------------------------------------


class DocExecutor(Executor):
    """Final node on the success path: generate PR-ready documentation."""

    def __init__(
        self,
        documentation: DocumentationAgent,
        workspace: WorkspaceHandle,
        *,
        usage_sink: TokenUsage,
        history_provider,
        executor_id: str = "doc",
    ) -> None:
        super().__init__(id=executor_id)
        self._documentation = documentation
        self._workspace = workspace
        self._usage = usage_sink
        self._history_provider = history_provider

    @handler
    async def document(
        self,
        audited: AuditedAttempt,
        ctx: WorkflowContext[PipelineResult, PipelineResult],
    ) -> None:
        diff = _safe_diff(self._workspace.get_diff)
        try:
            docs = self._documentation.document(
                diagnosis=audited.diagnosis,
                patch=audited.patch,
                audit=audited.audit,
                test_command=audited.inputs.test_command,
                diff=diff,
                usage_sink=self._usage,
            )
        except Exception as exc:  # noqa: BLE001
            log.exception("doc: documentation agent failed")
            # Still yield a SUCCESS — the repair worked, just no docs.
            await ctx.yield_output(
                PipelineResult(
                    status=RepairStatus.SUCCESS,
                    diagnosis=audited.diagnosis,
                    patch=audited.patch,
                    audit=audited.audit,
                    attempts=self._history_provider(),
                    final_diff=diff,
                    error=f"documentation_agent (non-fatal): {exc}",
                    usage=self._usage,
                )
            )
            return

        log.info("doc: documentation produced")
        await ctx.yield_output(
            PipelineResult(
                status=RepairStatus.SUCCESS,
                diagnosis=audited.diagnosis,
                patch=audited.patch,
                audit=audited.audit,
                documentation=docs,
                attempts=self._history_provider(),
                final_diff=diff,
                usage=self._usage,
            )
        )


# ----- helpers ----------------------------------------------------------


def _apply_patch(workspace: WorkspaceHandle, patch) -> None:
    """Write each FileChange to the workspace. Skips deletes with a warning."""
    for change in patch.changes:
        if change.operation == FileOperation.DELETE:
            log.warning(
                "patch: delete operation requested for %s but not supported "
                "in Phase 5; skipping",
                change.path,
            )
            continue
        if change.new_content is None:
            log.warning(
                "patch: %s op for %s has no content; skipping",
                change.operation,
                change.path,
            )
            continue
        workspace.write_file(change.path, change.new_content)


def _safe_diff(diff_provider) -> str:
    try:
        return diff_provider()
    except Exception:  # noqa: BLE001
        log.warning("failed to capture diff", exc_info=True)
        return ""


def _summarize_failure(attempt: ValidatedAttempt) -> str:
    runner_note = _runner_diagnosis(attempt)
    sections = []
    if runner_note:
        sections.extend(["## Runner status", runner_note, ""])
    sections.extend(
        [
            "## Failure details",
            f"exit_code={attempt.exit_code}",
            f"---- stdout ----\n{attempt.stdout}",
            f"---- stderr ----\n{attempt.stderr}",
        ]
    )
    return "\n".join(sections)


# Stderr substrings that mean "the shell/OS couldn't find or execute the
# binary" regardless of the exit code the shell happened to report.
_RUNNER_MISSING_PHRASES = (
    "command not found",
    "no such file or directory",
    ": not found",  # POSIX sh form
)


def _runner_diagnosis(attempt: ValidatedAttempt) -> str | None:
    """Detect 'the test command itself couldn't run' cases.

    POSIX shells return 127 when the binary isn't on PATH and 126 when
    it's found but not executable. Some shells surface these as exit 1
    with the diagnostic in stderr instead. Either way, the right next
    step is NOT to keep retrying the same patch — it's to revisit the
    test command or the workspace setup. Surface that prominently so
    the planner/debugger sees it on the retry.
    """
    if attempt.exit_code in (126, 127):
        return (
            f"exit {attempt.exit_code} = 'command not found' / 'not "
            "executable'. The test runner couldn't start — the binary "
            "isn't on PATH in the workspace, or the test command is wrong "
            "for this repo (e.g. `pytest` in a JavaScript project). "
            "DO NOT retry the same patch; revisit the test command "
            "or surface that this codebase can't validate the requested "
            "artifact as-is."
        )
    stderr_lower = (attempt.stderr or "").lower()
    if any(phrase in stderr_lower for phrase in _RUNNER_MISSING_PHRASES):
        return (
            "stderr indicates the test runner couldn't be found or "
            "executed (see stderr below). DO NOT retry the same patch; "
            "revisit the test command or workspace setup."
        )
    return None
