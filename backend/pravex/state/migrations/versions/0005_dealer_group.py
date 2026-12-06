"""Dealer-group membership for Promise Network (tenant-wide read, own-rooftop write).

Revision ID: 0005_dealer_group
Revises: 0004_repair_semantics
Create Date: 2026-12-04
"""

from __future__ import annotations

from alembic import op

from pravex.state.schema import DEALER_GROUP_DDL, build_dealer_group_sql

revision = "0005_dealer_group"
down_revision = "0004_repair_semantics"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pg = op.get_bind().dialect.name == "postgresql"
    ddl = DEALER_GROUP_DDL if pg else DEALER_GROUP_DDL.replace("DOUBLE PRECISION", "REAL").replace("BOOLEAN", "INTEGER").replace("TRUE", "1")
    for stmt in [x.strip() for x in ddl.split(";") if x.strip()]:
        op.execute(stmt)
    if pg:
        for stmt in [x.strip() for x in build_dealer_group_sql().split("\n") if x.strip()]:
            op.execute(stmt)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS dealer_group_member CASCADE")
