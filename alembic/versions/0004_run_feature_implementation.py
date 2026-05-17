"""add runs.run_type + runs.feature_spec; runs.ci_log becomes nullable

Phase 14 introduces a second pipeline mode — Feature Implementation —
that takes a prose spec instead of a failing CI log. The Run row gains:

  * `run_type` ("ci_repair" | "feature_implementation"), default
    "ci_repair" so existing rows keep their meaning.
  * `feature_spec` — the prose; null for CI repair runs.

And `ci_log` becomes nullable (was NOT NULL) — null for feature runs.

The constraint "exactly one of ci_log / feature_spec is set" is enforced
at the API layer rather than at the DB layer. A CHECK constraint would
work too, but Alembic on SQLite makes that more painful than it's
worth and the API layer already validates.

Revision ID: 0004
Revises: 0003
Create Date: 2026-05-16
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.add_column(
            sa.Column(
                "run_type",
                sa.String(length=40),
                nullable=False,
                server_default="ci_repair",
            )
        )
        batch.add_column(
            sa.Column("feature_spec", sa.Text(), nullable=True)
        )
        # Make ci_log nullable — feature_implementation rows have no log.
        batch.alter_column("ci_log", nullable=True)


def downgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.alter_column("ci_log", nullable=False)
        batch.drop_column("feature_spec")
        batch.drop_column("run_type")
