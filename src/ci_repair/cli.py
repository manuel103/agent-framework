from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from ci_repair.agent import (
    DEFAULT_EFFORT,
    DEFAULT_MAX_ITERATIONS,
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    RepairAgent,
)
from ci_repair.models import RepairStatus
from workspace_runtime import WorkspaceRuntime


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ci-repair",
        description="Autonomous CI repair: clone a repo, fix a failing test, "
        "produce a patch.",
    )
    p.add_argument("--repo-url", required=True, help="Repository URL to clone")
    p.add_argument("--branch", required=True, help="Branch to check out")
    p.add_argument(
        "--test",
        required=True,
        dest="test_command",
        help="Test command that defines success (e.g. 'pytest tests/foo.py')",
    )
    p.add_argument(
        "--log-file",
        required=True,
        type=Path,
        help="Path to a file containing the failing CI output",
    )
    p.add_argument("--task", help="Optional operator note giving extra context")
    p.add_argument(
        "--git-token",
        help="Optional token for private repos (also reads $GIT_TOKEN if unset)",
    )
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    p.add_argument("--max-iterations", type=int, default=DEFAULT_MAX_ITERATIONS)
    p.add_argument(
        "--effort",
        default=DEFAULT_EFFORT,
        choices=["low", "medium", "high", "xhigh", "max"],
    )
    p.add_argument(
        "--orchestrator",
        action="store_true",
        help=(
            "Use the DAG orchestrator (Planner -> Repair -> Validate -> Router) "
            "instead of the single-agent loop. Adds one planner LLM call per run "
            "and supports orchestrator-level retries."
        ),
    )
    p.add_argument(
        "--max-attempts",
        type=int,
        default=3,
        help="Orchestrator-level retry cap (only used with --orchestrator).",
    )
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    if not args.log_file.exists():
        print(f"error: log file {args.log_file} not found", file=sys.stderr)
        return 2
    ci_log = args.log_file.read_text(encoding="utf-8", errors="replace")

    import os

    git_token = args.git_token or os.environ.get("GIT_TOKEN")

    runtime = WorkspaceRuntime()
    print(f"Creating workspace for {args.repo_url}@{args.branch}…", file=sys.stderr)
    workspace = runtime.create_workspace(
        repo_url=args.repo_url,
        branch=args.branch,
        git_token=git_token,
    )

    agent = RepairAgent(
        model=args.model,
        max_tokens=args.max_tokens,
        max_iterations=args.max_iterations,
        effort=args.effort,
    )
    try:
        if args.orchestrator:
            from ci_agents import (
                CodeWriterAgent,
                DebuggerAgent,
                DocumentationAgent,
                SecurityAuditorAgent,
            )
            from orchestrator import CIRepairPipeline

            pipeline = CIRepairPipeline(
                debugger=DebuggerAgent(model=args.model, effort=args.effort),
                code_writer=CodeWriterAgent(model=args.model, effort=args.effort),
                auditor=SecurityAuditorAgent(model=args.model, effort=args.effort),
                documentation=DocumentationAgent(model=args.model, effort=args.effort),
                max_attempts=args.max_attempts,
            )
            result = pipeline.run_sync(
                workspace,
                ci_log=ci_log,
                test_command=args.test_command,
                user_task=args.task,
            )
        else:
            result = agent.repair(
                workspace,
                ci_log=ci_log,
                test_command=args.test_command,
                user_task=args.task,
            )
    finally:
        workspace.destroy()

    if args.orchestrator:
        _print_pipeline_report(result)
    else:
        _print_report(result)
    return 0 if result.status == RepairStatus.SUCCESS else 1


def _print_report(result) -> None:
    print()
    print(f"Status:        {result.status.value}")
    print(f"Iterations:    {result.iterations}")
    print(
        "Tokens:        "
        f"in={result.usage.input_tokens} out={result.usage.output_tokens} "
        f"cache_read={result.usage.cache_read_input_tokens} "
        f"cache_write={result.usage.cache_creation_input_tokens}"
    )
    if result.final_diagnosis:
        print()
        print("Diagnosis:")
        print(f"  {result.final_diagnosis}")
    if result.final_fix_summary:
        print()
        print("Fix summary:")
        print(f"  {result.final_fix_summary}")
    if result.error_message:
        print()
        print(f"Error: {result.error_message}")
    if result.diff:
        print()
        print("---- diff ----")
        print(result.diff)


def _print_pipeline_report(result) -> None:
    print()
    print(f"Status:        {result.status.value}")
    print(f"Attempts:      {result.attempt_count}")
    print(
        "Tokens:        "
        f"in={result.usage.input_tokens} out={result.usage.output_tokens} "
        f"cache_read={result.usage.cache_read_input_tokens} "
        f"cache_write={result.usage.cache_creation_input_tokens}"
    )
    if result.diagnosis:
        d = result.diagnosis
        print()
        print("Diagnosis:")
        print(f"  hypothesis:  {d.root_cause_hypothesis}")
        print(f"  fix:         {d.recommended_fix}")
        print(f"  files:       {', '.join(d.files_to_modify)}")
        print(f"  confidence:  {d.confidence:.2f}")
        if d.evidence:
            print("  evidence:")
            for ev in d.evidence:
                print(f"    - {ev.statement} (source: {ev.source})")
    if result.patch:
        print()
        print(f"Patch:         {len(result.patch.changes)} change(s)")
        print(f"  summary:     {result.patch.summary}")
    if result.audit:
        a = result.audit
        print()
        print(f"Security audit: approved={a.approved}, risks={len(a.risks)}")
        if a.risks:
            for risk in a.risks:
                print(f"  - [{risk.severity.value}] {risk.category}: {risk.detail}")
        if a.notes:
            print(f"  notes:       {a.notes}")
    if result.documentation:
        doc = result.documentation
        print()
        print("Documentation:")
        print(f"  pr title:    {doc.pr_title}")
        print()
        print("---- pr description ----")
        print(doc.pr_description)
    if result.attempts:
        last = result.attempts[-1]
        print()
        print(f"Final validation: exit={last.exit_code} passed={last.passed}")
    if result.error:
        print()
        print(f"Error: {result.error}")
    if result.final_diff:
        print()
        print("---- diff ----")
        print(result.final_diff)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
