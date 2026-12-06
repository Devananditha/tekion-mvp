"""Repair semantics and component bindings on repair_order / operation (blueprint s10-s12).

Revision ID: 0004_repair_semantics
Revises: 0003_recovery_run_roles
Create Date: 2026-12-03
"""

from __future__ import annotations

from alembic import op

from pravex.state.schema import REPAIR_SEMANTICS_COLUMNS

revision = "0004_repair_semantics"
down_revision = "0003_recovery_run_roles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pg = op.get_bind().dialect.name == "postgresql"
    for table, col, ddl in REPAIR_SEMANTICS_COLUMNS:
        if pg:
            op.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {ddl}")
        else:
            op.execute(
                f"ALTER TABLE {table} ADD COLUMN {col} {ddl.replace('JSONB', 'TEXT').replace(chr(39) + '[]' + chr(39) + '::jsonb', chr(39) + '[]' + chr(39))}"
            )


def downgrade() -> None:
    for table, col, _ in reversed(REPAIR_SEMANTICS_COLUMNS):
        op.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS {col}")
