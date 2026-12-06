#!/bin/sh
# Creates the restricted application role. Runs once, when the Postgres volume is first initialised.
# The schema owner (POSTGRES_USER) runs migrations; the API and worker connect as pravex_app,
# which has no SUPERUSER / BYPASSRLS, so row-level security always applies.
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<SQL
DO \$\$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pravex_app') THEN
    CREATE ROLE pravex_app LOGIN PASSWORD '${PRAVEX_APP_PASSWORD:-pravex_app_dev}' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
  END IF;
END \$\$;
SQL
