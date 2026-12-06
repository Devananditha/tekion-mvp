"""Per-rooftop Promise Quote calibration.

Revision ID: 0006_quote_calibration
Revises: 0005_dealer_group
Create Date: 2026-12-04
"""

from __future__ import annotations

from alembic import op

from pravex.state.schema import QUOTE_CALIBRATION_DDL, build_quote_calibration_sql

revision = "0006_quote_calibration"
down_revision = "0005_dealer_group"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pg = op.get_bind().dialect.name == "postgresql"
    ddl = QUOTE_CALIBRATION_DDL if pg else QUOTE_CALIBRATION_DDL.replace("JSONB", "TEXT")
    for stmt in [x.strip() for x in ddl.split(";") if x.strip()]:
        op.execute(stmt)
    if pg:
        for stmt in [x.strip() for x in build_quote_calibration_sql().split("\n") if x.strip()]:
            op.execute(stmt)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS quote_calibration CASCADE")
