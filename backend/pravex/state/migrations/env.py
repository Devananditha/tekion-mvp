from __future__ import annotations

import os

from alembic import context
from sqlalchemy import engine_from_config, pool

config = context.config
# Migrations run as the schema owner; the API and worker run as the restricted app role.
_url = os.getenv("PRAVEX_MIGRATION_DATABASE_URL") or os.getenv("PRAVEX_DATABASE_URL")
if _url:
    config.set_main_option("sqlalchemy.url", _url)


def run_migrations_online() -> None:
    connectable = engine_from_config(config.get_section(config.config_ini_section, {}), prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
