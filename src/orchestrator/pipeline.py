from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from agent_framework import WorkflowBuilder

from ci_agents.code_writer import CodeWriterAgent
from ci_agents.debugger import DebuggerAgent
from ci_agents.documentation import DocumentationAgent
from ci_agents.security_auditor import SecurityAuditorAgent
from ci_repair.models import RepairStatus, TokenUsage
from file_intelligence.indexer import RepoIndexer
from file_intelligence.ranker import FileRanker
from orchestrator.executors import (
    AuditExecutor,
    DebugExecutor,
    DocExecutor,
    IndexExecutor,
    PatchExecutor,
    RouterExecutor,
    ValidateExecutor,
)
from orchestrator.models import PipelineInputs, PipelineResult

if TYPE_CHECKING:
    from workspace_runtime.workspace import WorkspaceHandle

log = logging.getLogger(__name__)


class CIRepairPipeline:
    """Multi-agent CI repair pipeline.

    DAG:
        Index → Debug → Patch → Validate → Router
                  ↑                          ├── pass → Audit → Doc → output
                  └──────────────────────────┤── retry (router → debug)
                                             └── max  → output (no audit/doc)

    Construct one instance per run. Per-run state (token usage, attempt
    history) lives on the executors.
    """

    def __init__(
        self,
        *,
        debugger: DebuggerAgent,
        code_writer: CodeWriterAgent,
        auditor: SecurityAuditorAgent,
        documentation: DocumentationAgent,
        indexer: RepoIndexer | None = None,
        ranker: FileRanker | None = None,
        max_attempts: int = 3,
    ) -> None:
        self._debugger = debugger
        self._code_writer = code_writer
        self._auditor = auditor
        self._documentation = documentation
        self._indexer = indexer or RepoIndexer()
        self._ranker = ranker or FileRanker()
        self._max_attempts = max_attempts

    def run_sync(
        self,
        workspace: WorkspaceHandle,
        *,
        ci_log: str,
        test_command: str,
        user_task: str | None = None,
    ) -> PipelineResult:
        return asyncio.run(
            self.run(
                workspace,
                ci_log=ci_log,
                test_command=test_command,
                user_task=user_task,
            )
        )

    async def run(
        self,
        workspace: WorkspaceHandle,
        *,
        ci_log: str,
        test_command: str,
        user_task: str | None = None,
    ) -> PipelineResult:
        usage = TokenUsage()

        index_exec = IndexExecutor(
            workspace, indexer=self._indexer, ranker=self._ranker
        )
        debug_exec = DebugExecutor(
            self._debugger, workspace, usage_sink=usage
        )
        patch_exec = PatchExecutor(
            self._code_writer, workspace, usage_sink=usage
        )
        validate_exec = ValidateExecutor(workspace, test_command=test_command)
        router_exec = RouterExecutor(
            max_attempts=self._max_attempts,
            usage_sink=usage,
            diff_provider=workspace.get_diff,
        )
        audit_exec = AuditExecutor(
            self._auditor, workspace, usage_sink=usage
        )
        doc_exec = DocExecutor(
            self._documentation,
            workspace,
            usage_sink=usage,
            history_provider=lambda: list(router_exec._history),  # noqa: SLF001
        )

        builder = WorkflowBuilder(start_executor=index_exec)
        builder.add_edge(index_exec, debug_exec)
        builder.add_edge(debug_exec, patch_exec)
        builder.add_edge(patch_exec, validate_exec)
        builder.add_edge(validate_exec, router_exec)
        builder.add_edge(router_exec, debug_exec)   # retry back-edge
        builder.add_edge(router_exec, audit_exec)   # success → audit
        builder.add_edge(audit_exec, doc_exec)
        workflow = builder.build()

        inputs = PipelineInputs(
            ci_log=ci_log, test_command=test_command, user_task=user_task
        )
        started = datetime.now(UTC)

        try:
            run_result = await workflow.run(inputs)
        except Exception as exc:  # noqa: BLE001
            log.exception("pipeline failed")
            return PipelineResult(
                status=RepairStatus.ERROR,
                error=f"{type(exc).__name__}: {exc}",
                usage=usage,
                started_at=started,
                completed_at=datetime.now(UTC),
            )

        outputs = run_result.get_outputs()
        if not outputs:
            return PipelineResult(
                status=RepairStatus.ERROR,
                error="workflow finished without yielding an output",
                usage=usage,
                started_at=started,
                completed_at=datetime.now(UTC),
            )
        result: PipelineResult = outputs[-1]
        result.started_at = started
        if result.completed_at is None:
            result.completed_at = datetime.now(UTC)
        return result
