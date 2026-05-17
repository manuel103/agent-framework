"""add runs.github_installation_id

Persists the GitHub App installation id from the webhook so the workspace
factory can mint a fresh installation token at pipeline-start time — the
webhook-time token would be expired by then (10min lifetime, pipelines
run for several minutes).

Revision ID: 0002
Revises: 0001
Create Date: 2026-05-16
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.add_column(
            sa.Column("github_installation_id", sa.Integer(), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.drop_column("github_installation_id")
