"""Planner job queue (planning moves out of the web request; workers claim with SKIP LOCKED).

Revision ID: 0007_planner_job
Revises: 0006_quote_calibration
Create Date: 2026-12-04
"""

from __future__ import annotations

from alembic import op

from pravex.state.schema import PLANNER_JOB_DDL, build_planner_job_sql

revision = "0007_planner_job"
down_revision = "0006_quote_calibration"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pg = op.get_bind().dialect.name == "postgresql"
    ddl = PLANNER_JOB_DDL if pg else PLANNER_JOB_DDL.replace("JSONB", "TEXT").replace("DOUBLE PRECISION", "REAL")
    for stmt in [x.strip() for x in ddl.split(";") if x.strip()]:
        op.execute(stmt)
    if pg:
        for stmt in [x.strip() for x in build_planner_job_sql().split("\n") if x.strip()]:
            op.execute(stmt)


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS pravex_claim_planner_job(TEXT, DOUBLE PRECISION)")
    op.execute("DROP TABLE IF EXISTS planner_job CASCADE")
