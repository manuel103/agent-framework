"""CILogFetcher — pull logs from the failing jobs of a workflow run.

GitHub job logs include setup/teardown noise. We tail the last N lines per
failing job; the relevant failure output is almost always at the end. The
debugger agent gets all this concatenated as `ci_log`.
"""
from __future__ import annotations

import logging
import re

from github_integration.client import GitHubAPIError, GitHubClient
from github_integration.models import FailingJob, JobLogs

log = logging.getLogger(__name__)

DEFAULT_TAIL_LINES = 1000
# Strip GitHub's per-line timestamp prefix: "2026-05-16T14:23:01.5234567Z "
_TIMESTAMP_PREFIX_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+Z\s",
)


class CILogFetcher:
    def __init__(
        self,
        client: GitHubClient,
        *,
        tail_lines: int = DEFAULT_TAIL_LINES,
        strip_timestamps: bool = True,
    ) -> None:
        self._client = client
        self._tail_lines = tail_lines
        self._strip_timestamps = strip_timestamps

    def fetch_failing_job_logs(
        self,
        owner: str,
        repo: str,
        run_id: int,
    ) -> tuple[list[FailingJob], list[JobLogs]]:
        """Returns (failed_jobs, logs_for_each_failed_job).

        Jobs whose logs we couldn't fetch (deleted, expired, permissions) are
        included in `failed_jobs` but absent from `logs_for_each_failed_job`.
        """
        all_jobs = self._client.list_run_jobs(owner, repo, run_id)
        failing = [j for j in all_jobs if j.failed]
        log.info(
            "ci_logs: %d total jobs, %d failed", len(all_jobs), len(failing)
        )

        results: list[JobLogs] = []
        for job in failing:
            try:
                raw = self._client.get_job_logs(owner, repo, job.id)
            except GitHubAPIError as exc:
                log.warning(
                    "ci_logs: failed to fetch logs for job %s (%d): %s",
                    job.name,
                    job.id,
                    exc.message,
                )
                continue
            content, total_lines = self._postprocess(raw)
            results.append(
                JobLogs(
                    job_id=job.id,
                    job_name=job.name,
                    content=content,
                    total_lines=total_lines,
                )
            )

        return failing, results

    def stitch_ci_log(self, jobs: list[JobLogs]) -> str:
        """Concatenate fetched logs into the single `ci_log` string the debugger expects."""
        if not jobs:
            return ""
        if len(jobs) == 1:
            return jobs[0].content
        sections: list[str] = []
        for log_entry in jobs:
            sections.append(
                f"===== job: {log_entry.job_name} (id={log_entry.job_id}) =====\n"
                f"{log_entry.content}"
            )
        return "\n\n".join(sections)

    # ----- internals -----------------------------------------------------

    def _postprocess(self, raw: str) -> tuple[str, int]:
        lines = raw.splitlines()
        total = len(lines)
        if self._strip_timestamps:
            lines = [_TIMESTAMP_PREFIX_RE.sub("", line) for line in lines]
        if total > self._tail_lines:
            lines = lines[-self._tail_lines:]
            lines.insert(0, f"... [{total - self._tail_lines} lines truncated]")
        return "\n".join(lines), total
