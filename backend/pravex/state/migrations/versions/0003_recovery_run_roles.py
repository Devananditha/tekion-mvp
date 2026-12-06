"""Recovery_run ledger, outbox scan function, restricted app-role grants, append-only audit.

Revision ID: 0003_recovery_run_roles
Revises: 0002_pnl_statement
Create Date: 2026-12-03
"""

from __future__ import annotations

from alembic import op

from pravex.state.schema import RECOVERY_RUN_DDL, build_recovery_run_sql

revision = "0003_recovery_run_roles"
down_revision = "0002_pnl_statement"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for stmt in [s.strip() for s in RECOVERY_RUN_DDL.split(";") if s.strip()]:
        op.execute(stmt)
    if op.get_bind().dialect.name == "postgresql":
        for stmt in [s.strip() for s in build_recovery_run_sql().split("\n") if s.strip()]:
            op.execute(stmt)


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS pravex_rooftops_with_pending_outbox()")
    op.execute("DROP TABLE IF EXISTS recovery_run CASCADE")
