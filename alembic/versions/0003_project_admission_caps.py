"""add projects.max_concurrent_runs + projects.monthly_token_budget

Per-project admission control: cap simultaneous in-flight runs and the
monthly token spend. Both nullable — None = unlimited, preserving the
existing behaviour for projects created before this migration.

Revision ID: 0003
Revises: 0002
Create Date: 2026-05-16
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.add_column(
            sa.Column("max_concurrent_runs", sa.Integer(), nullable=True)
        )
        batch.add_column(
            sa.Column("monthly_token_budget", sa.Integer(), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.drop_column("monthly_token_budget")
        batch.drop_column("max_concurrent_runs")
