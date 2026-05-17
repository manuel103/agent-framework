"""POST /webhooks/github — receives GitHub webhook deliveries.

We only handle `workflow_run.completed` events with `conclusion: failure`
or `timed_out`. Everything else is a 200 OK with `{status: ignored}` so
GitHub stops retrying. Signature verification uses HMAC-SHA256 against
`settings.github_webhook_secret`.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request, status

from api.deps import SettingsDep
from api.services.auto_trigger import handle_failed_workflow_run

log = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


_INTERESTING_CONCLUSIONS = {"failure", "timed_out"}


@router.post("/github", status_code=status.HTTP_202_ACCEPTED)
async def github_webhook(
    request: Request,
    background: BackgroundTasks,
    settings: SettingsDep,
    x_hub_signature_256: Annotated[str | None, Header()] = None,
    x_github_event: Annotated[str | None, Header()] = None,
    x_github_delivery: Annotated[str | None, Header()] = None,
) -> dict[str, str]:
    raw_body = await request.body()

    # Signature verification. We require a secret in production but allow
    # empty for local dev (with a loud log line).
    if settings.github_webhook_secret:
        if not _verify_signature(
            raw_body, x_hub_signature_256, settings.github_webhook_secret
        ):
            log.warning(
                "webhook: signature verification failed (delivery=%s, event=%s)",
                x_github_delivery,
                x_github_event,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="invalid signature",
            )
    else:
        log.warning(
            "webhook: GITHUB_WEBHOOK_SECRET is empty; signature not verified "
            "(delivery=%s) — set it in production",
            x_github_delivery,
        )

    if x_github_event == "ping":
        return {"status": "pong"}
    if x_github_event != "workflow_run":
        return {"status": "ignored", "reason": f"event={x_github_event}"}

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="invalid JSON body",
        ) from exc

    if payload.get("action") != "completed":
        return {"status": "ignored", "reason": f"action={payload.get('action')}"}

    workflow_run = payload.get("workflow_run") or {}
    conclusion = workflow_run.get("conclusion")
    if conclusion not in _INTERESTING_CONCLUSIONS:
        return {"status": "ignored", "reason": f"conclusion={conclusion}"}

    repository = payload.get("repository") or {}
    full_name = repository.get("full_name")
    if not full_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="payload missing repository.full_name",
        )

    # When a GitHub App delivers a webhook, the payload's `installation`
    # object identifies which install fired it. PAT-style webhooks (repo-
    # level, configured manually) don't include this — both shapes are
    # accepted; the auto-trigger picks the right credential downstream.
    installation = payload.get("installation") or {}
    installation_id = installation.get("id")

    # Hand off to the auto-trigger handler. It runs in a BackgroundTask so we
    # return 202 within GitHub's delivery timeout, even though the handler
    # itself talks to the GitHub API and database.
    background.add_task(
        _run_handler,
        full_name,
        workflow_run,
        x_github_delivery,
        installation_id,
    )

    return {"status": "queued", "repo": full_name}


def _run_handler(
    full_name: str,
    workflow_run: dict,
    delivery_id: str | None,
    installation_id: int | None,
) -> None:
    outcome = handle_failed_workflow_run(
        full_name, workflow_run, installation_id=installation_id
    )
    log.info(
        "webhook: delivery=%s repo=%s installation=%s triggered=%s reason=%s run_id=%s",
        delivery_id,
        full_name,
        installation_id,
        outcome.triggered,
        outcome.reason,
        outcome.run_id,
    )


def _verify_signature(
    body: bytes, header: str | None, secret: str
) -> bool:
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    received = header[len("sha256=") :]
    return hmac.compare_digest(expected, received)
