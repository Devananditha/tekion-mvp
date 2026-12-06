"""Add pnl_statement table with tenant-scoped cross-rooftop SELECT RLS policy.

Revision ID: 0002_pnl_statement
Revises: 0001_baseline
Create Date: 2026-12-03
"""

from __future__ import annotations

from alembic import op

from pravex.state.schema import PNL_STATEMENT_DDL, build_pnl_rls_sql

revision = "0002_pnl_statement"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for stmt in [s.strip() for s in PNL_STATEMENT_DDL.split(";") if s.strip()]:
        op.execute(stmt)
    if op.get_bind().dialect.name == "postgresql":
        for stmt in [s.strip() for s in build_pnl_rls_sql().split(";") if s.strip()]:
            op.execute(stmt)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS pnl_statement CASCADE")
