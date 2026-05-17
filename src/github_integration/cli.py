"""CLI: `ci-repair-github` — end-to-end repair driven by a GitHub Actions run.

Flow:
    1. Fetch workflow run + repo metadata
    2. Fetch logs from failing jobs
    3. Clone the head_branch into a workspace
    4. Run the multi-agent pipeline
    5. On success, push a new branch and open a PR with the doc agent's output
"""
from __future__ import annotations

import argparse
import logging
import os
import sys

from ci_agents import (
    CodeWriterAgent,
    DebuggerAgent,
    DocumentationAgent,
    SecurityAuditorAgent,
)
from ci_repair.models import RepairStatus
from github_integration.ci_logs import CILogFetcher
from github_integration.client import GitHubAPIError, GitHubClient
from github_integration.models import WorkflowRun
from github_integration.pull_requests import (
    PullRequestCreator,
    build_branch_name,
    build_commit_message,
    build_pr_body,
)
from orchestrator.pipeline import CIRepairPipeline
from workspace_runtime import WorkspaceRuntime


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ci-repair-github",
        description=(
            "Autonomous CI repair driven by a GitHub Actions workflow run. "
            "Fetches the failure, runs the repair pipeline, and opens a PR."
        ),
    )
    p.add_argument(
        "--repo",
        required=True,
        help="GitHub repo in 'owner/name' form, e.g. 'octocat/Hello-World'",
    )
    p.add_argument(
        "--run-id",
        required=True,
        type=int,
        help="GitHub Actions workflow run ID to repair",
    )
    p.add_argument(
        "--test",
        required=True,
        dest="test_command",
        help=(
            "Test command that defines success in the workspace, e.g. "
            "'pytest tests/' — used to validate the repair. Required for now; "
            "future work could extract from the workflow YAML."
        ),
    )
    p.add_argument(
        "--task",
        help="Optional operator note giving extra context to the debugger.",
    )
    p.add_argument(
        "--token",
        help=(
            "GitHub Personal Access Token. Defaults to $GITHUB_TOKEN. "
            "Needs scopes: actions:read, contents:write, pull_requests:write."
        ),
    )
    p.add_argument(
        "--max-attempts",
        type=int,
        default=3,
        help="Orchestrator-level retry cap.",
    )
    p.add_argument(
        "--model",
        default="claude-opus-4-7",
        help="Claude model used by all four agents.",
    )
    p.add_argument(
        "--effort",
        default="high",
        choices=["low", "medium", "high", "xhigh", "max"],
    )
    p.add_argument(
        "--draft",
        action="store_true",
        help="Open the PR as a draft instead of ready for review.",
    )
    p.add_argument(
        "--no-pr",
        action="store_true",
        help="Run the repair but don't push or open a PR. Useful for testing.",
    )
    p.add_argument(
        "--tail-lines",
        type=int,
        default=1000,
        help="Per failing job, keep at most this many trailing log lines.",
    )
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    token = args.token or os.environ.get("GITHUB_TOKEN")
    if not token:
        print(
            "error: GitHub token required. Pass --token or set $GITHUB_TOKEN.",
            file=sys.stderr,
        )
        return 2

    try:
        owner, repo_name = args.repo.split("/", 1)
    except ValueError:
        print(f"error: --repo must be 'owner/name', got {args.repo!r}", file=sys.stderr)
        return 2

    with GitHubClient(token=token) as gh:
        try:
            run = gh.get_workflow_run(owner, repo_name, args.run_id)
        except GitHubAPIError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 3

        if not run.failed:
            conclusion = run.conclusion.value if run.conclusion else "None"
            print(
                f"error: run {run.id} is not in a failed state "
                f"(status={run.status.value}, conclusion={conclusion})",
                file=sys.stderr,
            )
            return 4

        try:
            repo_info = gh.get_repo(owner, repo_name)
        except GitHubAPIError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 3

        log_fetcher = CILogFetcher(gh, tail_lines=args.tail_lines)
        failing_jobs, job_logs = log_fetcher.fetch_failing_job_logs(
            owner, repo_name, args.run_id
        )
        if not job_logs:
            print(
                f"error: no fetchable logs for any failing job in run {args.run_id}",
                file=sys.stderr,
            )
            return 5
        ci_log = log_fetcher.stitch_ci_log(job_logs)

        print(
            f"Run #{run.run_number} on {run.head_branch} ({run.short_sha}): "
            f"{len(failing_jobs)} failing job(s), {len(job_logs)} log(s) fetched",
            file=sys.stderr,
        )

        runtime = WorkspaceRuntime()
        print(
            f"Cloning {repo_info.clone_url}@{run.head_branch}…",
            file=sys.stderr,
        )
        workspace = runtime.create_workspace(
            repo_url=repo_info.clone_url,
            branch=run.head_branch,
            git_token=token,
        )

        try:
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

            _print_run_summary(run, result, file=sys.stderr)

            if result.status != RepairStatus.SUCCESS:
                print(
                    f"\nRepair did not succeed (status={result.status.value}).",
                    file=sys.stderr,
                )
                return 1

            if args.no_pr:
                print(
                    "\n--no-pr set; skipping push and PR creation.", file=sys.stderr
                )
                if result.documentation:
                    print()
                    print("---- proposed PR title ----")
                    print(result.documentation.pr_title)
                    print()
                    print("---- proposed PR body ----")
                    print(result.documentation.pr_description)
                return 0

            if not result.documentation:
                print(
                    "error: documentation agent produced no output; "
                    "cannot draft PR. The repair succeeded — apply manually "
                    "from the diff.",
                    file=sys.stderr,
                )
                return 6

            creator = PullRequestCreator(gh)
            branch = build_branch_name(run_id=run.id, head_sha=run.head_sha)
            commit_msg = build_commit_message(result.documentation.pr_title)
            pr_body = build_pr_body(
                result.documentation.pr_description,
                run_id=run.id,
                run_url=run.html_url,
            )

            try:
                pr = creator.create(
                    workspace,
                    owner=owner,
                    repo=repo_name,
                    base_branch=run.head_branch,
                    new_branch=branch,
                    commit_message=commit_msg,
                    pr_title=result.documentation.pr_title,
                    pr_body=pr_body,
                    git_token=token,
                    draft=args.draft,
                )
            except (RuntimeError, GitHubAPIError) as exc:
                print(f"\nerror: failed to open PR: {exc}", file=sys.stderr)
                return 7

            print(f"\nOpened PR #{pr.number}: {pr.html_url}")
            return 0
        finally:
            workspace.destroy()


def _print_run_summary(run: WorkflowRun, result, *, file) -> None:
    print(f"\nStatus:      {result.status.value}", file=file)
    print(f"Attempts:    {result.attempt_count}", file=file)
    print(
        f"Tokens:      in={result.usage.input_tokens} "
        f"out={result.usage.output_tokens} "
        f"cache_read={result.usage.cache_read_input_tokens}",
        file=file,
    )
    if result.diagnosis:
        d = result.diagnosis
        print(f"Diagnosis:   {d.root_cause_hypothesis} (confidence {d.confidence:.2f})", file=file)
    if result.audit and result.audit.risks:
        print(f"Audit risks: {len(result.audit.risks)}", file=file)
        for risk in result.audit.risks:
            print(
                f"  - [{risk.severity.value}] {risk.category}: {risk.detail}",
                file=file,
            )


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
