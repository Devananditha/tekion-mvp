"""Canonical DDL for PostgreSQL (with RLS) and SQLite WAL (for local/hermetic tests)."""

from __future__ import annotations

POSTGRES_DDL = """
CREATE TABLE IF NOT EXISTS rooftop_meta (
    tenant_id TEXT NOT NULL, rooftop_id TEXT NOT NULL,
    state_version INT NOT NULL DEFAULT 1, now_min INT NOT NULL DEFAULT 480,
    timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata', calendar_json JSONB NOT NULL,
    PRIMARY KEY (tenant_id, rooftop_id)
);
CREATE TABLE IF NOT EXISTS bay (
    tenant_id TEXT NOT NULL, rooftop_id TEXT NOT NULL, bay_id TEXT NOT NULL,
    version INT NOT NULL DEFAULT 1, bay_type TEXT NOT NULL, capabilities JSONB NOT NULL,
    max_lift_kg INT NOT NULL, online BOOLEAN NOT NULL DEFAULT TRUE,
    PRIMARY KEY (tenant_id, rooftop_id, bay_id)
);
CREATE TABLE IF NOT EXISTS technician (
    tenant_id TEXT NOT NULL, rooftop_id TEXT NOT NULL, tech_id TEXT NOT NULL,
    version INT NOT NULL DEFAULT 1, name TEXT NOT NULL, skills JSONB NOT NULL,
    certifications JSONB NOT NULL, cert_valid_until_min INT NOT NULL DEFAULT 1440,
    available_from INT NOT NULL DEFAULT 480, available_to INT NOT NULL DEFAULT 1080,
    PRIMARY KEY (tenant_id, rooftop_id, tech_id)
);
CREATE TABLE IF NOT EXISTS part_inventory (
    tenant_id TEXT NOT NULL, rooftop_id TEXT NOT NULL, part_id TEXT NOT NULL,
    version INT NOT NULL DEFAULT 1, qty_on_hand INT NOT NULL, qty_reserved INT NOT NULL DEFAULT 0,
    fitment_verified BOOLEAN NOT NULL DEFAULT TRUE, ready_at_min INT NOT NULL DEFAULT 480,
    quote_fresh BOOLEAN NOT NULL DEFAULT TRUE,
    PRIMARY KEY (tenant_id, rooftop_id, part_id)
);
CREATE TABLE IF NOT EXISTS part_reservation (
    reservation_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, rooftop_id TEXT NOT NULL,
    part_id TEXT NOT NULL, ro_id TEXT NOT NULL, proposal_id TEXT NOT NULL,
    qty INT NOT NULL CHECK (qty > 0), expires_at TIMESTAMPTZ NOT NULL, status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS repair_order (
    tenant_id TEXT NOT NULL, rooftop_id TEXT NOT NULL, ro_id TEXT NOT NULL,
    version INT NOT NULL DEFAULT 1, vehicle_token TEXT NOT NULL, promise_min INT NOT NULL,
    status TEXT NOT NULL, priority INT NOT NULL,
    gross_contribution_usd DOUBLE PRECISION NOT NULL DEFAULT 200.0,
    lateness_penalty_usd_per_min DOUBLE PRECISION NOT NULL DEFAULT 2.5,
    vehicle_state TEXT NOT NULL DEFAULT 'MOBILE', immobilised_bay_id TEXT,
    telemetry_fresh BOOLEAN NOT NULL DEFAULT TRUE,
    concern TEXT, vehicle_asset_id TEXT, vehicle_label TEXT,
    PRIMARY KEY (tenant_id, rooftop_id, ro_id)
);
CREATE TABLE IF NOT EXISTS operation (
    tenant_id TEXT NOT NULL, rooftop_id TEXT NOT NULL, op_id TEXT NOT NULL, ro_id TEXT NOT NULL,
    version INT NOT NULL DEFAULT 1, duration_min INT NOT NULL CHECK (duration_min > 0),
    required_skill TEXT NOT NULL, required_cert TEXT,
    required_bay_capability TEXT NOT NULL DEFAULT 'general', vehicle_weight_kg INT NOT NULL DEFAULT 1800,
    start_min INT, end_min INT, bay_id TEXT, tech_id TEXT, state TEXT NOT NULL,
    depends_on JSONB NOT NULL DEFAULT '[]'::jsonb, required_parts JSONB NOT NULL DEFAULT '[]'::jsonb,
    operation_code TEXT, description TEXT, finding TEXT, component_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    mapping_state TEXT NOT NULL DEFAULT 'UNRESOLVED', mapping_system TEXT, mapping_evidence TEXT,
    PRIMARY KEY (tenant_id, rooftop_id, op_id)
);
CREATE TABLE IF NOT EXISTS supplier_offer (
    tenant_id TEXT NOT NULL, rooftop_id TEXT NOT NULL, offer_id TEXT NOT NULL,
    version INT NOT NULL DEFAULT 1, supplier_id TEXT NOT NULL, part_id TEXT NOT NULL,
    qty_available INT NOT NULL, fitment_verified BOOLEAN NOT NULL DEFAULT TRUE,
    quote_fresh BOOLEAN NOT NULL DEFAULT TRUE, geo_reachable BOOLEAN NOT NULL DEFAULT TRUE,
    receiving_feasible BOOLEAN NOT NULL DEFAULT TRUE,
    unit_price_usd DOUBLE PRECISION NOT NULL, freight_usd DOUBLE PRECISION NOT NULL,
    eta_p50_min INT NOT NULL, eta_p90_min INT NOT NULL,
    PRIMARY KEY (tenant_id, rooftop_id, offer_id)
);
CREATE TABLE IF NOT EXISTS disruption_event (
    event_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, rooftop_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL, payload JSONB NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, rooftop_id, idempotency_key)
);
CREATE TABLE IF NOT EXISTS proposal (
    proposal_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, rooftop_id TEXT NOT NULL,
    proposer_id TEXT NOT NULL, policy_version TEXT NOT NULL, proposal_hash TEXT NOT NULL,
    actions JSONB NOT NULL, read_set JSONB NOT NULL, read_set_hash TEXT NOT NULL,
    source_events JSONB NOT NULL DEFAULT '[]'::jsonb, verification JSONB,
    expires_at TEXT NOT NULL, status TEXT NOT NULL, solver_status TEXT,
    idempotency_key TEXT NOT NULL, commit_result JSONB,
    UNIQUE (tenant_id, rooftop_id, idempotency_key)
);
CREATE TABLE IF NOT EXISTS approval (
    approval_id TEXT PRIMARY KEY, proposal_id TEXT NOT NULL, tenant_id TEXT NOT NULL,
    rooftop_id TEXT NOT NULL, actor_id TEXT NOT NULL, actor_role TEXT NOT NULL,
    reason TEXT NOT NULL, proposal_hash TEXT NOT NULL, approved_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    seq BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, rooftop_id TEXT NOT NULL,
    kind TEXT NOT NULL, payload JSONB NOT NULL, prev_hash TEXT NOT NULL,
    row_hash TEXT NOT NULL, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (
    outbox_id TEXT PRIMARY KEY, proposal_id TEXT NOT NULL, tenant_id TEXT NOT NULL,
    rooftop_id TEXT NOT NULL, action_type TEXT NOT NULL, payload JSONB NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE, status TEXT NOT NULL,
    attempts INT NOT NULL DEFAULT 0, next_attempt_at TEXT, last_error TEXT
);
CREATE INDEX IF NOT EXISTS idx_op_ro ON operation (tenant_id, rooftop_id, ro_id);
CREATE INDEX IF NOT EXISTS idx_audit_chain ON audit_log (tenant_id, rooftop_id, seq);
CREATE INDEX IF NOT EXISTS idx_outbox_poll ON outbox (status, next_attempt_at);
"""

RLS_TABLES = (
    "rooftop_meta",
    "bay",
    "technician",
    "part_inventory",
    "part_reservation",
    "repair_order",
    "operation",
    "supplier_offer",
    "disruption_event",
    "proposal",
    "approval",
    "audit_log",
    "outbox",
)


def build_postgres_rls_sql() -> str:
    stmts: list[str] = []
    for tbl in RLS_TABLES:
        stmts.append(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")
        stmts.append(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;")
        stmts.append(f"DROP POLICY IF EXISTS tenant_iso_{tbl} ON {tbl};")
        stmts.append(
            f"CREATE POLICY tenant_iso_{tbl} ON {tbl} "
            f"USING (tenant_id = current_setting('app.tenant_id', true) "
            f"AND rooftop_id = current_setting('app.rooftop_id', true));"
        )
    return "\n".join(stmts)


PNL_STATEMENT_DDL = """
CREATE TABLE IF NOT EXISTS pnl_statement (
    pnl_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    rooftop_id TEXT NOT NULL,
    currency TEXT NOT NULL,
    payload JSONB NOT NULL,
    recorded_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pnl_scope ON pnl_statement (tenant_id, rooftop_id, recorded_at);
"""


def build_pnl_rls_sql() -> str:
    """
    Tenant-scoped RLS for pnl_statement:
    - SELECT permits cross-rooftop reads within the authenticated tenant when app.rooftop_id = '*'.
    - INSERT/UPDATE/DELETE remain strictly scoped to exact (app.tenant_id, app.rooftop_id).
    """
    return "\n".join(
        [
            "ALTER TABLE pnl_statement ENABLE ROW LEVEL SECURITY;",
            "ALTER TABLE pnl_statement FORCE ROW LEVEL SECURITY;",
            "DROP POLICY IF EXISTS tenant_iso_pnl_statement ON pnl_statement;",
            "DROP POLICY IF EXISTS tenant_iso_pnl_statement_select ON pnl_statement;",
            "DROP POLICY IF EXISTS tenant_iso_pnl_statement_write ON pnl_statement;",
            (
                "CREATE POLICY tenant_iso_pnl_statement_select ON pnl_statement FOR SELECT "
                "USING (tenant_id = current_setting('app.tenant_id', true) "
                "AND (current_setting('app.rooftop_id', true) = '*' "
                "OR rooftop_id = current_setting('app.rooftop_id', true)));"
            ),
            (
                "CREATE POLICY tenant_iso_pnl_statement_write ON pnl_statement FOR ALL "
                "USING (tenant_id = current_setting('app.tenant_id', true) "
                "AND rooftop_id = current_setting('app.rooftop_id', true)) "
                "WITH CHECK (tenant_id = current_setting('app.tenant_id', true) "
                "AND rooftop_id = current_setting('app.rooftop_id', true));"
            ),
        ]
    )


SQLITE_DDL = (
    (POSTGRES_DDL + PNL_STATEMENT_DDL)
    .replace("JSONB", "TEXT")
    .replace("::jsonb", "")
    .replace("TIMESTAMPTZ NOT NULL DEFAULT now()", "TEXT NOT NULL DEFAULT ''")
    .replace("TIMESTAMPTZ", "TEXT")
    .replace("BIGSERIAL PRIMARY KEY", "INTEGER PRIMARY KEY AUTOINCREMENT")
    .replace("DOUBLE PRECISION", "REAL")
    .replace("BOOLEAN", "INTEGER")
    .replace("TRUE", "1")
)


RECOVERY_RUN_DDL = """
CREATE TABLE IF NOT EXISTS recovery_run (
    run_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, rooftop_id TEXT NOT NULL,
    proposal_id TEXT, state_version INT NOT NULL, planner TEXT NOT NULL,
    payload JSONB NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_recovery_scope ON recovery_run (tenant_id, rooftop_id, created_at);
CREATE INDEX IF NOT EXISTS idx_recovery_proposal ON recovery_run (proposal_id);
"""

APP_ROLE = "pravex_app"


def build_recovery_run_sql() -> str:
    """Recovery_run + RLS, a definer function for the outbox worker's rooftop scan,
    and grants for the restricted application role (created by deploy/postgres/init)."""
    stmts = [
        "ALTER TABLE recovery_run ENABLE ROW LEVEL SECURITY;",
        "ALTER TABLE recovery_run FORCE ROW LEVEL SECURITY;",
        "DROP POLICY IF EXISTS tenant_iso_recovery_run ON recovery_run;",
        (
            "CREATE POLICY tenant_iso_recovery_run ON recovery_run "
            "USING (tenant_id = current_setting('app.tenant_id', true) "
            "AND (rooftop_id = current_setting('app.rooftop_id', true) "
            "OR current_setting('app.rooftop_id', true) = '*')) "
            "WITH CHECK (tenant_id = current_setting('app.tenant_id', true) "
            "AND rooftop_id = current_setting('app.rooftop_id', true));"
        ),
        (
            "CREATE OR REPLACE FUNCTION pravex_rooftops_with_pending_outbox() "
            "RETURNS TABLE(tenant_id TEXT, rooftop_id TEXT) LANGUAGE sql SECURITY DEFINER "
            "SET search_path = public AS $fn$ SELECT DISTINCT o.tenant_id, o.rooftop_id FROM outbox o "
            "WHERE o.status IN ('PENDING','FAILED','UNCERTAIN') $fn$;"
        ),
        (
            "DO $grant$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '" + APP_ROLE + "') THEN "
            "GRANT USAGE ON SCHEMA public TO " + APP_ROLE + "; "
            "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO " + APP_ROLE + "; "
            "REVOKE UPDATE, DELETE ON audit_log FROM " + APP_ROLE + "; "
            "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO " + APP_ROLE + "; "
            "GRANT EXECUTE ON FUNCTION pravex_rooftops_with_pending_outbox() TO " + APP_ROLE + "; "
            "END IF; END $grant$;"
        ),
    ]
    return "\n".join(stmts)


SQLITE_DDL = SQLITE_DDL + RECOVERY_RUN_DDL.replace("JSONB", "TEXT")


REPAIR_SEMANTICS_COLUMNS = [
    ("repair_order", "concern", "TEXT"),
    ("repair_order", "vehicle_asset_id", "TEXT"),
    ("repair_order", "vehicle_label", "TEXT"),
    ("operation", "operation_code", "TEXT"),
    ("operation", "description", "TEXT"),
    ("operation", "finding", "TEXT"),
    ("operation", "component_ids", "JSONB NOT NULL DEFAULT '[]'::jsonb"),
    ("operation", "mapping_state", "TEXT NOT NULL DEFAULT 'UNRESOLVED'"),
    ("operation", "mapping_system", "TEXT"),
    ("operation", "mapping_evidence", "TEXT"),
]


# ----- Promise Network: dealer-group membership -----
DEALER_GROUP_DDL = """
CREATE TABLE IF NOT EXISTS dealer_group_member (
    tenant_id TEXT NOT NULL, rooftop_id TEXT NOT NULL, group_id TEXT NOT NULL,
    display_name TEXT NOT NULL, lat DOUBLE PRECISION NOT NULL, lon DOUBLE PRECISION NOT NULL,
    shares_capacity BOOLEAN NOT NULL DEFAULT TRUE,
    PRIMARY KEY (tenant_id, rooftop_id)
);
CREATE INDEX IF NOT EXISTS idx_dealer_group ON dealer_group_member (tenant_id, group_id);
"""


def build_dealer_group_sql() -> str:
    """Members are readable across the tenant (a store must see its sisters to quote them); a store can
    only write its own membership."""
    return "\n".join(
        [
            "ALTER TABLE dealer_group_member ENABLE ROW LEVEL SECURITY;",
            "ALTER TABLE dealer_group_member FORCE ROW LEVEL SECURITY;",
            "DROP POLICY IF EXISTS dgm_select ON dealer_group_member;",
            "DROP POLICY IF EXISTS dgm_write ON dealer_group_member;",
            "CREATE POLICY dgm_select ON dealer_group_member FOR SELECT USING (tenant_id = current_setting('app.tenant_id', true));",
            (
                "CREATE POLICY dgm_write ON dealer_group_member FOR ALL "
                "USING (tenant_id = current_setting('app.tenant_id', true) AND rooftop_id = current_setting('app.rooftop_id', true)) "
                "WITH CHECK (tenant_id = current_setting('app.tenant_id', true) AND rooftop_id = current_setting('app.rooftop_id', true));"
            ),
            (
                "DO $grant$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '" + APP_ROLE + "') THEN "
                "GRANT SELECT, INSERT, UPDATE, DELETE ON dealer_group_member TO " + APP_ROLE + "; END IF; END $grant$;"
            ),
        ]
    )


SQLITE_DDL = SQLITE_DDL + DEALER_GROUP_DDL.replace("DOUBLE PRECISION", "REAL").replace("BOOLEAN", "INTEGER").replace("TRUE", "1")


# ----- Promise Quote calibration (per rooftop, fitted from its own quote history) -----
QUOTE_CALIBRATION_DDL = """
CREATE TABLE IF NOT EXISTS quote_calibration (
    tenant_id TEXT NOT NULL, rooftop_id TEXT NOT NULL,
    mapping_json JSONB NOT NULL, history_quotes INT NOT NULL, fitted_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, rooftop_id)
);
"""


def build_quote_calibration_sql() -> str:
    return "\n".join(
        [
            "ALTER TABLE quote_calibration ENABLE ROW LEVEL SECURITY;",
            "ALTER TABLE quote_calibration FORCE ROW LEVEL SECURITY;",
            "DROP POLICY IF EXISTS tenant_iso_quote_calibration ON quote_calibration;",
            (
                "CREATE POLICY tenant_iso_quote_calibration ON quote_calibration "
                "USING (tenant_id = current_setting('app.tenant_id', true) AND rooftop_id = current_setting('app.rooftop_id', true));"
            ),
            (
                "DO $grant$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '" + APP_ROLE + "') THEN "
                "GRANT SELECT, INSERT, UPDATE, DELETE ON quote_calibration TO " + APP_ROLE + "; END IF; END $grant$;"
            ),
        ]
    )


SQLITE_DDL = SQLITE_DDL + QUOTE_CALIBRATION_DDL.replace("JSONB", "TEXT")


# ----- planner job queue: planning leaves the web request; workers claim jobs across all API replicas -----
PLANNER_JOB_DDL = """
CREATE TABLE IF NOT EXISTS planner_job (
    job_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, rooftop_id TEXT NOT NULL,
    kind TEXT NOT NULL, budget_s DOUBLE PRECISION, requested_by_json JSONB NOT NULL,
    status TEXT NOT NULL, worker_id TEXT, attempts INT NOT NULL DEFAULT 0,
    created_s DOUBLE PRECISION NOT NULL, started_s DOUBLE PRECISION, finished_s DOUBLE PRECISION,
    result_json JSONB, error TEXT
);
CREATE INDEX IF NOT EXISTS idx_planner_job_queue ON planner_job (status, created_s);
CREATE INDEX IF NOT EXISTS idx_planner_job_scope ON planner_job (tenant_id, rooftop_id, created_s);
"""


def build_planner_job_sql() -> str:
    return "\n".join(
        [
            "ALTER TABLE planner_job ENABLE ROW LEVEL SECURITY;",
            "ALTER TABLE planner_job FORCE ROW LEVEL SECURITY;",
            "DROP POLICY IF EXISTS tenant_iso_planner_job ON planner_job;",
            (
                "CREATE POLICY tenant_iso_planner_job ON planner_job "
                "USING (tenant_id = current_setting('app.tenant_id', true) AND rooftop_id = current_setting('app.rooftop_id', true));"
            ),
            # the only cross-tenant operation: a worker claims the oldest queued (or abandoned) job, SKIP LOCKED
            (
                "CREATE OR REPLACE FUNCTION pravex_claim_planner_job(worker TEXT, stale_s DOUBLE PRECISION) "
                "RETURNS TABLE(job_id TEXT, tenant_id TEXT, rooftop_id TEXT) LANGUAGE sql SECURITY DEFINER "
                "SET search_path = public AS $fn$ "
                "UPDATE planner_job p SET status = 'RUNNING', worker_id = worker, started_s = extract(epoch from clock_timestamp()), attempts = p.attempts + 1 "
                "WHERE p.job_id = (SELECT q.job_id FROM planner_job q WHERE q.status = 'QUEUED' "
                "OR (q.status = 'RUNNING' AND q.started_s < extract(epoch from clock_timestamp()) - stale_s AND q.attempts < 3) "
                "ORDER BY q.created_s FOR UPDATE SKIP LOCKED LIMIT 1) "
                "RETURNING p.job_id, p.tenant_id, p.rooftop_id $fn$;"
            ),
            (
                "DO $grant$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '" + APP_ROLE + "') THEN "
                "GRANT SELECT, INSERT, UPDATE, DELETE ON planner_job TO " + APP_ROLE + "; "
                "GRANT EXECUTE ON FUNCTION pravex_claim_planner_job(TEXT, DOUBLE PRECISION) TO " + APP_ROLE + "; END IF; END $grant$;"
            ),
        ]
    )


SQLITE_DDL = SQLITE_DDL + PLANNER_JOB_DDL.replace("JSONB", "TEXT").replace("DOUBLE PRECISION", "REAL")
