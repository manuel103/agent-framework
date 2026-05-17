"""GitHubClient — thin httpx wrapper for the endpoints we use.

Reads-only auth uses a fine-grained PAT with `actions: read` + `contents: read`.
Write paths (creating PRs) need `pull_requests: write`. Pushing branches uses
the workspace's git, not this client.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from github_integration.models import (
    CreatedPullRequest,
    FailingJob,
    RepoInfo,
    WorkflowRun,
)

log = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://api.github.com"
DEFAULT_TIMEOUT = 30.0


class GitHubAPIError(RuntimeError):
    """Raised on non-2xx responses or unexpected payloads."""

    def __init__(
        self,
        status: int,
        message: str,
        *,
        response: httpx.Response | None = None,
    ) -> None:
        super().__init__(f"GitHub API error {status}: {message}")
        self.status = status
        self.message = message
        self.response = response


class GitHubClient:
    """Sync client. The orchestrator runs in a Celery worker — sync is fine.

    Pass `http=httpx.Client(transport=MockTransport(...))` in tests to avoid
    real network calls.
    """

    def __init__(
        self,
        token: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
        http: httpx.Client | None = None,
    ) -> None:
        if not token:
            raise ValueError("token is required")
        self._token = token
        self._owns_http = http is None
        self._http = http or httpx.Client(
            base_url=base_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "autonomous-ci-repair/0.1",
            },
            timeout=timeout,
            follow_redirects=True,
        )

    def __enter__(self) -> GitHubClient:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    # ----- read paths ---------------------------------------------------

    def get_repo(self, owner: str, repo: str) -> RepoInfo:
        resp = self._get(f"/repos/{owner}/{repo}")
        return RepoInfo.model_validate(resp)

    def get_workflow_run(self, owner: str, repo: str, run_id: int) -> WorkflowRun:
        resp = self._get(f"/repos/{owner}/{repo}/actions/runs/{run_id}")
        return WorkflowRun.model_validate(resp)

    def list_run_jobs(self, owner: str, repo: str, run_id: int) -> list[FailingJob]:
        """List all jobs in the run. The caller filters by `.failed`."""
        resp = self._get(
            f"/repos/{owner}/{repo}/actions/runs/{run_id}/jobs",
            params={"per_page": 100},
        )
        jobs_raw = resp.get("jobs", [])
        return [FailingJob.model_validate(j) for j in jobs_raw]

    def get_job_logs(self, owner: str, repo: str, job_id: int) -> str:
        """Returns the raw plain-text log for a job.

        GitHub returns logs as a redirect to a signed URL. httpx follows the
        redirect by default; the response body is the text log.
        """
        response = self._http.get(f"/repos/{owner}/{repo}/actions/jobs/{job_id}/logs")
        if response.status_code != 200:
            raise GitHubAPIError(
                response.status_code,
                f"failed to fetch logs for job {job_id}",
                response=response,
            )
        # The signed S3 URL doesn't echo Content-Type=text/plain — just use bytes.
        try:
            return response.text
        except Exception as exc:  # noqa: BLE001
            raise GitHubAPIError(
                response.status_code, f"job {job_id} logs are not utf-8 text: {exc}"
            ) from exc

    # ----- write paths --------------------------------------------------

    def create_pull_request(
        self,
        owner: str,
        repo: str,
        *,
        head: str,
        base: str,
        title: str,
        body: str,
        draft: bool = False,
    ) -> CreatedPullRequest:
        payload = {
            "title": title,
            "head": head,
            "base": base,
            "body": body,
            "draft": draft,
        }
        resp = self._post(f"/repos/{owner}/{repo}/pulls", json=payload)
        return CreatedPullRequest.model_validate(resp)

    # ----- internals ----------------------------------------------------

    def _get(self, path: str, *, params: dict[str, Any] | None = None) -> dict[str, Any]:
        response = self._http.get(path, params=params)
        return self._unwrap(response, path)

    def _post(self, path: str, *, json: dict[str, Any]) -> dict[str, Any]:
        response = self._http.post(path, json=json)
        return self._unwrap(response, path)

    def _unwrap(self, response: httpx.Response, path: str) -> dict[str, Any]:
        if 200 <= response.status_code < 300:
            try:
                data = response.json()
            except Exception as exc:  # noqa: BLE001
                raise GitHubAPIError(
                    response.status_code,
                    f"{path}: response is not JSON: {exc}",
                    response=response,
                ) from exc
            if not isinstance(data, dict):
                raise GitHubAPIError(
                    response.status_code,
                    f"{path}: expected object response, got {type(data).__name__}",
                    response=response,
                )
            return data
        # Try to surface GitHub's `message` field for a useful error.
        message = _extract_error_message(response, path)
        raise GitHubAPIError(response.status_code, message, response=response)


def _extract_error_message(response: httpx.Response, path: str) -> str:
    try:
        payload = response.json()
    except Exception:  # noqa: BLE001
        return f"{path}: {response.text[:200]}"
    if isinstance(payload, dict):
        msg = payload.get("message")
        if isinstance(msg, str):
            return f"{path}: {msg}"
    return f"{path}: {response.text[:200]}"
