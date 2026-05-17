"""FastAPI dependencies: DB session + API-key auth → current Organization."""
from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.config import Settings, get_settings
from api.db import get_db
from api.models import Organization

DbDep = Annotated[Session, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def require_org(
    db: DbDep,
    settings: SettingsDep,
    x_api_key: Annotated[str | None, Header()] = None,
) -> Organization:
    """Validate the X-API-Key header against the configured key and resolve
    the default organization. Multi-tenant rewrite is straightforward later:
    look up org by api_key hash instead of comparing to a global key.
    """
    if not x_api_key or not secrets.compare_digest(x_api_key, settings.api_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or missing X-API-Key",
        )
    org = db.execute(
        select(Organization).where(Organization.name == settings.default_org_name)
    ).scalar_one_or_none()
    if org is None:
        # Auto-create on first authenticated request — keeps `docker compose up`
        # → `curl` working without a setup step.
        org = Organization(name=settings.default_org_name)
        db.add(org)
        db.commit()
        db.refresh(org)
    return org


OrgDep = Annotated[Organization, Depends(require_org)]
