"""FastAPI application entry point.

Run locally with:
    uvicorn api.main:app --reload
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.config import get_settings
from api.db import Base, get_engine, init_engine
from api.routers import projects, runs, webhooks

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    init_engine(settings.database_url)
    if settings.auto_create_schema:
        log.info("auto_create_schema: creating all tables")
        Base.metadata.create_all(get_engine())
    # Initialize observability. No-op when keys aren't configured.
    from observability import flush, init

    init(
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key,
        host=settings.langfuse_host,
    )
    try:
        yield
    finally:
        flush()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Autonomous CI Repair API",
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=False,
    )

    app.include_router(projects.router)
    app.include_router(runs.router)
    app.include_router(webhooks.router)

    @app.get("/health", tags=["meta"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
