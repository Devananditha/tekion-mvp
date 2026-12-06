"""Clean baseline schema with PostgreSQL Row-Level Security."""

from __future__ import annotations

from alembic import op

from pravex.state.schema import POSTGRES_DDL, RLS_TABLES, build_postgres_rls_sql

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    for stmt in [s.strip() for s in POSTGRES_DDL.split(";") if s.strip()]:
        op.execute(stmt)
    if op.get_bind().dialect.name == "postgresql":
        for stmt in [s.strip() for s in build_postgres_rls_sql().split(";") if s.strip()]:
            op.execute(stmt)


def downgrade() -> None:
    for tbl in reversed(RLS_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {tbl} CASCADE")
