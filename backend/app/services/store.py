from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.domain.scenario import SCENARIO_ID, build_scenario, snapshot_hash
from app.services.eta_stats import evaluate_offer_eta
from app.services.ledger import TICK_MINUTES, scenario_now_min

GENESIS_HASH = "0" * 64
IDENTITY_ADAPTER_LABEL = "local_demo_header_adapter_not_production_auth"


def _compute_audit_record_hash(
    *,
    seq: int,
    audit_id: str,
    tenant_id: str,
    proposal_id: str | None,
    event_type: str,
    actor_json: str,
    payload_json: str,
    created_at: str,
    prev_hash: str,
    hmac_key: str | None = None,
) -> str:
    """Compute deterministic SHA-256 or keyed HMAC-SHA256 link for one local SQLite audit row."""
    canonical = json.dumps(
        {
            "seq": seq,
            "audit_id": audit_id,
            "tenant_id": tenant_id,
            "proposal_id": proposal_id,
            "event_type": event_type,
            "actor_json": actor_json,
            "payload_json": payload_json,
            "created_at": created_at,
            "prev_hash": prev_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    key = hmac_key if hmac_key is not None else os.getenv("PRAVEX_AUDIT_HMAC_KEY")
    if key:
        return hmac.new(key.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _project_event_onto_state(state: dict, event: dict) -> None:
    """Apply supported live operational event deltas onto rooftop_state in-place."""
    etype = str(event.get("event_type") or "")
    ev_payload = dict(event.get("payload") or {})
    now_m = scenario_now_min(state)
    tick_minutes = int(state.get("operating_calendar", {}).get("tick_minutes", TICK_MINUTES))

    if etype == "SUPPLIER_ETA_UPDATE":
        part_id = ev_payload.get("part_id") or event.get("part_id")
        rev_eta = ev_payload.get("revised_eta_min") or event.get("revised_eta_min")
        sup_id = ev_payload.get("supplier_id") or event.get("supplier_id")
        if part_id and rev_eta is not None and part_id in state.get("parts", {}):
            rev_val = int(rev_eta)
            part = state["parts"][part_id]
            offers = state.get("supplier_offers", [])
            eligible = [
                o
                for o in offers
                if o.get("part_id") == part_id
                and o.get("fitment") == part.get("fitment")
                and o.get("stock_status") == "IN_STOCK"
                and o.get("quote_valid")
                and o.get("fresh")
                and o.get("geographically_feasible") is not False
                and o.get("receiving_feasible") is not False
            ]
            if sup_id:
                targets = [o for o in eligible if o.get("supplier_id") == sup_id]
            else:
                hotshot = [
                    o
                    for o in eligible
                    if any(
                        tok in f"{o.get('supplier_id', '')} {o.get('supplier_name', '')}".lower()
                        for tok in ("hotshot", "rush", "courier", "local")
                    )
                ]
                targets = hotshot or eligible
            for off in targets:
                old_p50 = int(off.get("eta_p50", rev_val))
                delta = rev_val - old_p50
                off["eta_p50"] = rev_val
                if off.get("eta_p10") is not None:
                    off["eta_p10"] = max(480, min(rev_val, int(off["eta_p10"]) + delta))
                else:
                    off["eta_p10"] = max(480, rev_val - 15)
                if off.get("eta_p90") is not None:
                    off["eta_p90"] = max(rev_val, int(off["eta_p90"]) + delta)
                else:
                    off["eta_p90"] = rev_val + 15
                if off.get("eta_samples"):
                    shifted = [max(480, int(s) + delta) for s in off["eta_samples"]]
                    probe = evaluate_offer_eta({**off, "eta_samples": shifted}, tick_minutes=tick_minutes)
                    if probe["eta_p50"] == rev_val:
                        off["eta_samples"] = shifted
                    else:
                        off["eta_samples"] = [off["eta_p10"], rev_val, rev_val, rev_val, off["eta_p90"]]
                else:
                    off["eta_samples"] = [off["eta_p10"], rev_val, rev_val, rev_val, off["eta_p90"]]
                evaluated = evaluate_offer_eta(off, tick_minutes=tick_minutes)
                off["eta_stats"] = evaluated.get("eta_stats")
                off["version"] = int(off.get("version", 1)) + 1
        return

    if etype == "PARTS_DELAY":
        part_id = ev_payload.get("part_id") or event.get("part_id")
        rev_eta = ev_payload.get("revised_eta_min") or event.get("revised_eta_min")
        if part_id and rev_eta is not None and part_id in state.get("parts", {}):
            rev_val = int(rev_eta)
            part = state["parts"][part_id]
            orig_eta = int(ev_payload.get("original_eta_min", part.get("ready_at", 480)))
            part["ready_at"] = rev_val
            part["status"] = "DELAYED"
            part["version"] = int(part.get("version", 1)) + 1
            state.setdefault("disruptions", []).append(
                {
                    "event_id": event["event_id"],
                    "type": "PARTS_DELAY",
                    "target": event.get("target"),
                    "part_id": part_id,
                    "original_eta_min": orig_eta,
                    "revised_eta_min": rev_val,
                    "delay_min": max(0, rev_val - orig_eta),
                    "observed_at_min": int(ev_payload.get("observed_at_min", now_m)),
                }
            )
        return

    if etype == "TECH_ABSENCE":
        tech_ids = {t["id"] for t in state.get("technicians", [])}
        tech_id = ev_payload.get("technician_id") or (
            event.get("target") if event.get("target") in tech_ids else None
        )
        a_from = ev_payload.get("absent_from_min") or event.get("absent_from_min")
        a_to = ev_payload.get("absent_to_min") or event.get("absent_to_min")
        if tech_id and tech_id in tech_ids and a_from is not None and a_to is not None:
            state.setdefault("disruptions", []).append(
                {
                    "event_id": event["event_id"],
                    "type": "TECH_ABSENCE",
                    "target": tech_id,
                    "absent_from_min": int(a_from),
                    "absent_to_min": int(a_to),
                    "observed_at_min": int(ev_payload.get("observed_at_min", now_m)),
                }
            )
            for tech in state.get("technicians", []):
                if tech["id"] == tech_id:
                    tech["version"] = int(tech.get("version", 1)) + 1
        return

    if etype == "BAY_OUTAGE":
        bay_ids = {b["id"] for b in state.get("bays", [])}
        bay_id = ev_payload.get("bay_id") or (
            event.get("target") if event.get("target") in bay_ids else None
        )
        o_from = ev_payload.get("offline_from_min") or event.get("offline_from_min")
        o_to = ev_payload.get("offline_to_min") or event.get("offline_to_min")
        if bay_id and bay_id in bay_ids and o_from is not None and o_to is not None:
            state.setdefault("disruptions", []).append(
                {
                    "event_id": event["event_id"],
                    "type": "BAY_OUTAGE",
                    "target": bay_id,
                    "offline_from_min": int(o_from),
                    "offline_to_min": int(o_to),
                    "observed_at_min": int(ev_payload.get("observed_at_min", now_m)),
                }
            )
            for bay in state.get("bays", []):
                if bay["id"] == bay_id:
                    bay["version"] = int(bay.get("version", 1)) + 1

ROOT = Path(__file__).resolve().parents[3]
DB_PATH = Path(os.getenv("PRAVEX_DB_PATH") or str(ROOT / "data" / "pravex.db"))
BLR_HERO_SCENARIO_ID = "BLR-HERO-01"
KNOWN_SCENARIOS: tuple[str, ...] = (SCENARIO_ID, BLR_HERO_SCENARIO_ID)


def load_scenario_state(scenario_id: str = SCENARIO_ID) -> dict:
    """Load an immutable fresh copy of a registered synthetic scenario without mixing currencies."""
    if scenario_id == SCENARIO_ID:
        return build_scenario()
    if scenario_id == BLR_HERO_SCENARIO_ID:
        blr_path = ROOT / "data" / "scenarios" / "blr_hero_01.json"
        if blr_path.exists():
            state = json.loads(blr_path.read_text(encoding="utf-8"))
        else:
            from app.datagen.generator import build_hero_day

            state = build_hero_day()
        state["scenario_id"] = BLR_HERO_SCENARIO_ID
        state["tenant_id"] = "tenant-demo"
        state["rooftop_id"] = "roof-demo"
        state["state_version"] = 42
        state["tick_minutes"] = int(state.get("tick_minutes", 5))
        state["currency"] = "INR"
        state["evidence_label"] = "SYNTHETIC — NOT OBSERVED DEALER PERFORMANCE"
        for op in state.get("operations", []):
            op.setdefault("version", 1)
        state["snapshot_hash"] = snapshot_hash(state)
        return state
    raise KeyError(f"Unknown synthetic scenario: {scenario_id}")


def _entity_versions(state: dict) -> dict[str, dict[str, int]]:
    """Extract version map across all core operational entity types in the snapshot."""
    versions: dict[str, dict[str, int]] = {
        "technicians": {x["id"]: int(x.get("version", 1)) for x in state.get("technicians", [])},
        "bays": {x["id"]: int(x.get("version", 1)) for x in state.get("bays", [])},
        "parts": {k: int(v.get("version", 1)) for k, v in state.get("parts", {}).items()},
        "repair_orders": {x["id"]: int(x.get("version", 1)) for x in state.get("repair_orders", [])},
        "supplier_offers": {x["supplier_id"]: int(x.get("version", 1)) for x in state.get("supplier_offers", [])},
        "operating_calendar": {"calendar": int(state.get("operating_calendar", {}).get("version", 1))},
    }
    if state.get("operations"):
        versions["operations"] = {
            x["operation_id"]: int(x.get("version", 1)) for x in state.get("operations", [])
        }
    return versions


def detect_read_set_mismatches(state: dict, read_set: dict) -> list[dict]:
    """Compare proposal read_set versions entity-by-entity against authoritative state."""
    actual_entities = _entity_versions(state)
    mismatches: list[dict] = []
    for group, actual_versions in actual_entities.items():
        for entity_id, expected_version in (read_set.get(group) or {}).items():
            actual_version = actual_versions.get(entity_id)
            if actual_version != expected_version:
                mismatches.append(
                    {
                        "entity_type": group,
                        "entity_id": entity_id,
                        "expected": expected_version,
                        "actual": actual_version,
                    }
                )
    return mismatches


def _build_outbox_intents(payload: dict, state: dict) -> list[dict]:
    """Build local simulated outbox intents for an authorised, current commit."""
    pid = payload["proposal_id"]
    orders_by_id = {o["id"]: o for o in state.get("repair_orders", [])}
    actions = payload.get("actions", [])
    intents: list[dict] = []

    if payload.get("supplier_id"):
        supplier_id = payload["supplier_id"]
        parts_needed = sorted({p for a in actions for p in a.get("required_parts", [])})
        intents.append(
            {
                "action_type": "HOLD_PART",
                "idempotency_key": f"commit:{pid}:HOLD_PART",
                "payload": {
                    "supplier_id": supplier_id,
                    "part_ids": parts_needed,
                    "note": "Local simulated intent only; no supplier PO dispatched",
                },
            }
        )

    rescheduled = [
        {
            "repair_order_id": a["repair_order_id"],
            "operation_id": a["operation_id"],
            "start_min": a["start_min"],
            "end_min": a["end_min"],
            "technician_id": a["technician_id"],
            "bay_id": a["bay_id"],
        }
        for a in actions
    ]
    intents.append(
        {
            "action_type": "RESCHEDULE_OPERATION",
            "idempotency_key": f"commit:{pid}:RESCHEDULE_OPERATION",
            "payload": {
                "operations": rescheduled,
                "note": "Local simulated intent only; host DMS remains authoritative",
            },
        }
    )

    crit_action = next(
        (
            a
            for a in actions
            if orders_by_id.get(a["repair_order_id"], {}).get("priority") == "CRITICAL"
        ),
        actions[0] if actions else None,
    )
    if crit_action:
        crit_ro_id = crit_action["repair_order_id"]
        crit_order = orders_by_id.get(crit_ro_id, {})
        crit_ro_end = max(
            (int(a["end_min"]) for a in actions if a["repair_order_id"] == crit_ro_id),
            default=int(crit_action["end_min"]),
        )
        intents.append(
            {
                "action_type": "UPDATE_PROMISE_DRAFT",
                "idempotency_key": f"commit:{pid}:UPDATE_PROMISE_DRAFT",
                "payload": {
                    "repair_order_id": crit_ro_id,
                    "original_promise_min": crit_order.get("promise_min"),
                    "revised_forecast_min": crit_ro_end,
                    "requires_human_send_approval": True,
                    "note": "Draft customer promise update only; no customer message sent",
                },
            }
        )

    return intents


class Store:
    def __init__(self, path: Path | None = None):
        self.path = path or DB_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.init()

    def connect(self):
        c = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        return c

    @contextmanager
    def connection(self):
        c = self.connect()
        try:
            yield c
        finally:
            c.close()

    def _seed_events(self, c, tenant: str, seeded: dict) -> None:
        ts = now()
        for disruption in seeded.get("disruptions", []):
            event = {
                **disruption,
                "event_type": disruption.get("type", "DISRUPTION"),
                "source": "synthetic-seed",
                "idempotency_key": f"seed:{disruption['event_id']}",
                "tenant_id": tenant,
            }
            c.execute(
                "INSERT INTO events VALUES(?,?,?,?,?)",
                (
                    event["event_id"],
                    tenant,
                    event["idempotency_key"],
                    json.dumps(event),
                    ts,
                ),
            )

    def init(self):
        with self.connection() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS rooftop_state (tenant_id TEXT PRIMARY KEY, state_json TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS scenario_baselines (tenant_id TEXT PRIMARY KEY, baseline_json TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS proposals (proposal_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, payload_json TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events (event_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, idempotency_key TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(tenant_id,idempotency_key));
                CREATE TABLE IF NOT EXISTS audit (audit_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, proposal_id TEXT, event_type TEXT NOT NULL, actor_json TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL, seq INTEGER NOT NULL DEFAULT 0, prev_hash TEXT NOT NULL DEFAULT '', record_hash TEXT NOT NULL DEFAULT '', UNIQUE(tenant_id, seq));
                CREATE TABLE IF NOT EXISTS outbox (outbox_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, proposal_id TEXT NOT NULL, action_type TEXT NOT NULL, idempotency_key TEXT NOT NULL, status TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(tenant_id, idempotency_key));
                CREATE TABLE IF NOT EXISTS approval_idempotency (tenant_id TEXT NOT NULL, idempotency_key TEXT NOT NULL, proposal_id TEXT NOT NULL, decision TEXT NOT NULL, response_json TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(tenant_id, idempotency_key));
                """
            )
            c.execute("BEGIN IMMEDIATE")
            try:
                audit_cols = {row[1] for row in c.execute("PRAGMA table_info(audit)").fetchall()}
                if "seq" not in audit_cols:
                    c.execute("ALTER TABLE audit ADD COLUMN seq INTEGER NOT NULL DEFAULT 0")
                if "prev_hash" not in audit_cols:
                    c.execute("ALTER TABLE audit ADD COLUMN prev_hash TEXT NOT NULL DEFAULT ''")
                if "record_hash" not in audit_cols:
                    c.execute("ALTER TABLE audit ADD COLUMN record_hash TEXT NOT NULL DEFAULT ''")
                c.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_audit_tenant_seq ON audit(tenant_id, seq) WHERE seq > 0"
                )
                outbox_ddl_row = c.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name='outbox'"
                ).fetchone()
                if outbox_ddl_row and "UNIQUE(tenant_id" not in outbox_ddl_row[0]:
                    c.execute(
                        "CREATE TABLE outbox_migrated (outbox_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, proposal_id TEXT NOT NULL, action_type TEXT NOT NULL, idempotency_key TEXT NOT NULL, status TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(tenant_id, idempotency_key))"
                    )
                    c.execute("INSERT INTO outbox_migrated SELECT * FROM outbox")
                    c.execute("DROP TABLE outbox")
                    c.execute("ALTER TABLE outbox_migrated RENAME TO outbox")
                if not c.execute("SELECT 1 FROM rooftop_state WHERE tenant_id='tenant-demo'").fetchone():
                    state = build_scenario()
                    ts = now()
                    c.execute(
                        "INSERT INTO rooftop_state VALUES(?,?,?)",
                        (state["tenant_id"], json.dumps(state), ts),
                    )
                    c.execute(
                        "INSERT OR IGNORE INTO scenario_baselines VALUES(?,?,?)",
                        (state["tenant_id"], json.dumps(state), ts),
                    )
                seeded = json.loads(
                    c.execute("SELECT state_json FROM rooftop_state WHERE tenant_id='tenant-demo'").fetchone()[0]
                )
                if not c.execute("SELECT 1 FROM scenario_baselines WHERE tenant_id='tenant-demo'").fetchone():
                    baseline = seeded if seeded.get("state_version") == 42 else build_scenario()
                    c.execute(
                        "INSERT INTO scenario_baselines VALUES(?,?,?)",
                        ("tenant-demo", json.dumps(baseline), now()),
                    )
                if not c.execute("SELECT 1 FROM events WHERE tenant_id='tenant-demo'").fetchone():
                    self._seed_events(c, "tenant-demo", seeded)
                c.commit()
            except Exception:
                c.rollback()
                raise

    def get_state(self, tenant: str = "tenant-demo"):
        with self.connection() as c:
            row = c.execute("SELECT state_json FROM rooftop_state WHERE tenant_id=?", (tenant,)).fetchone()
            if not row:
                raise KeyError("Tenant state not found")
            return json.loads(row[0])

    def get_baseline_state(self, tenant: str = "tenant-demo") -> dict:
        """Return immutable initial unmitigated baseline snapshot for comparative ledger metrics."""
        with self.connection() as c:
            row = c.execute("SELECT baseline_json FROM scenario_baselines WHERE tenant_id=?", (tenant,)).fetchone()
            if row:
                return json.loads(row[0])
        return build_scenario()

    def get_consistent_snapshots(self, tenant: str = "tenant-demo") -> tuple[dict, dict, dict | None]:
        """Read active state, baseline state, and latest committed proposal in one SQLite read transaction."""
        with self.connection() as c:
            c.execute("BEGIN")
            try:
                row = c.execute("SELECT state_json FROM rooftop_state WHERE tenant_id=?", (tenant,)).fetchone()
                if not row:
                    raise KeyError("Tenant state not found")
                state = json.loads(row[0])
                b_row = c.execute("SELECT baseline_json FROM scenario_baselines WHERE tenant_id=?", (tenant,)).fetchone()
                baseline = json.loads(b_row[0]) if b_row else state
                p_row = c.execute(
                    "SELECT payload_json FROM proposals WHERE tenant_id=? AND status='COMMITTED' ORDER BY rowid DESC LIMIT 1",
                    (tenant,),
                ).fetchone()
                committed = json.loads(p_row[0]) if p_row else None
                return state, baseline, committed
            finally:
                c.commit()

    def get_customer_projection_inputs(self, tenant: str = "tenant-demo") -> dict:
        """Read authoritative state, immutable baseline, proposals, and outbox in one read transaction."""
        with self.connection() as c:
            c.execute("BEGIN")
            try:
                row = c.execute("SELECT state_json FROM rooftop_state WHERE tenant_id=?", (tenant,)).fetchone()
                if not row:
                    raise KeyError("Tenant state not found")
                state = json.loads(row[0])
                b_row = c.execute("SELECT baseline_json FROM scenario_baselines WHERE tenant_id=?", (tenant,)).fetchone()
                baseline = json.loads(b_row[0]) if b_row else state
                proposals = [
                    json.loads(x[0])
                    for x in c.execute(
                        "SELECT payload_json FROM proposals WHERE tenant_id=? ORDER BY rowid DESC",
                        (tenant,),
                    )
                ]
                outbox = [
                    {
                        "outbox_id": x[0],
                        "proposal_id": x[1],
                        "action_type": x[2],
                        "status": x[3],
                        "payload": json.loads(x[4]),
                        "created_at": x[5],
                    }
                    for x in c.execute(
                        "SELECT outbox_id,proposal_id,action_type,status,payload_json,created_at FROM outbox WHERE tenant_id=? ORDER BY rowid DESC",
                        (tenant,),
                    )
                ]
                return {"state": state, "baseline": baseline, "proposals": proposals, "outbox": outbox}
            finally:
                c.commit()

    def list_scenarios(self, tenant: str = "tenant-demo") -> dict:
        """Return available synthetic demo scenarios and whichever scenario is currently loaded."""
        state = self.get_state(tenant)
        return {
            "active_scenario_id": state.get("scenario_id", SCENARIO_ID),
            "scenarios": [
                {
                    "scenario_id": SCENARIO_ID,
                    "label": "Stage 2 Golden Replay (USD)",
                    "currency": "USD",
                    "description": "4 bays, 6 technicians, 6 single-op ROs — Stage 2 canonical math fixture",
                    "is_synthetic": True,
                },
                {
                    "scenario_id": BLR_HERO_SCENARIO_ID,
                    "label": "Metro Auto Group Rooftop #01 — Whitefield, Bengaluru (INR)",
                    "currency": "INR",
                    "description": "10 bays, 16 technicians, 31 multi-op ROs (67 operations) synthetic digital twin",
                    "is_synthetic": True,
                },
            ],
        }

    def reset_demo(self, tenant: str = "tenant-demo", scenario_id: str = SCENARIO_ID) -> dict:
        """Reset all mutable tables for the synthetic rooftop back to the requested clean scenario seed."""
        state = load_scenario_state(scenario_id)
        state["tenant_id"] = tenant
        state["snapshot_hash"] = snapshot_hash(state)
        ts = now()
        c = self.connect()
        try:
            c.execute("BEGIN IMMEDIATE")
            for table in ("outbox", "approval_idempotency", "audit", "proposals", "events"):
                c.execute(f"DELETE FROM {table} WHERE tenant_id=?", (tenant,))
            c.execute(
                "INSERT OR REPLACE INTO rooftop_state VALUES(?,?,?)",
                (tenant, json.dumps(state), ts),
            )
            c.execute(
                "INSERT OR REPLACE INTO scenario_baselines VALUES(?,?,?)",
                (tenant, json.dumps(state), ts),
            )
            self._seed_events(c, tenant, state)
            c.commit()
            return state
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    def save_proposal(self, payload: dict):
        with self.connection() as c:
            c.execute(
                "INSERT INTO proposals VALUES(?,?,?,?,?)",
                (payload["proposal_id"], payload["tenant_id"], json.dumps(payload), payload["status"], now()),
            )

    def get_proposal(self, pid: str):
        with self.connection() as c:
            row = c.execute("SELECT payload_json FROM proposals WHERE proposal_id=?", (pid,)).fetchone()
            return json.loads(row[0]) if row else None

    def get_latest_committed_proposal(self, tenant: str = "tenant-demo") -> dict | None:
        with self.connection() as c:
            row = c.execute(
                "SELECT payload_json FROM proposals WHERE tenant_id=? AND status='COMMITTED' ORDER BY rowid DESC LIMIT 1",
                (tenant,),
            ).fetchone()
            return json.loads(row[0]) if row else None

    def get_latest_proposal(self, tenant: str = "tenant-demo") -> dict | None:
        with self.connection() as c:
            row = c.execute(
                "SELECT payload_json FROM proposals WHERE tenant_id=? ORDER BY rowid DESC LIMIT 1",
                (tenant,),
            ).fetchone()
            return json.loads(row[0]) if row else None

    def update_proposal(self, payload: dict):
        with self.connection() as c:
            c.execute(
                "UPDATE proposals SET payload_json=?,status=? WHERE proposal_id=?",
                (json.dumps(payload), payload["status"], payload["proposal_id"]),
            )

    def _append_audit_row(
        self,
        c,
        *,
        tenant_id: str,
        proposal_id: str | None,
        event_type: str,
        actor: dict | str,
        payload: dict | str,
        created_at: str | None = None,
        audit_id: str | None = None,
    ) -> dict:
        row = c.execute(
            "SELECT seq, record_hash FROM audit WHERE tenant_id=? ORDER BY seq DESC, rowid DESC LIMIT 1",
            (tenant_id,),
        ).fetchone()
        next_seq = int(row[0]) + 1 if row and int(row[0]) > 0 else 1
        prev_hash = str(row[1]) if row and row[1] else GENESIS_HASH
        aid = audit_id or str(uuid4())
        ts = created_at or now()
        actor_json = actor if isinstance(actor, str) else json.dumps(actor, sort_keys=True)
        payload_json = payload if isinstance(payload, str) else json.dumps(payload, sort_keys=True)
        record_hash = _compute_audit_record_hash(
            seq=next_seq,
            audit_id=aid,
            tenant_id=tenant_id,
            proposal_id=proposal_id,
            event_type=event_type,
            actor_json=actor_json,
            payload_json=payload_json,
            created_at=ts,
            prev_hash=prev_hash,
        )
        c.execute(
            "INSERT INTO audit(audit_id, tenant_id, proposal_id, event_type, actor_json, payload_json, created_at, seq, prev_hash, record_hash) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (aid, tenant_id, proposal_id, event_type, actor_json, payload_json, ts, next_seq, prev_hash, record_hash),
        )
        return {
            "audit_id": aid,
            "seq": next_seq,
            "prev_hash": prev_hash,
            "record_hash": record_hash,
            "created_at": ts,
        }

    def add_audit(self, tenant, proposal_id, event_type, actor, payload) -> dict:
        c = self.connect()
        try:
            c.execute("BEGIN IMMEDIATE")
            entry = self._append_audit_row(
                c,
                tenant_id=tenant,
                proposal_id=proposal_id,
                event_type=event_type,
                actor=actor,
                payload=payload,
            )
            c.commit()
            return entry
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    def verify_audit_chain(self, tenant: str = "tenant-demo") -> dict:
        """Recompute SHA-256 or HMAC-SHA256 hash chain across all persisted local SQLite audit rows."""
        hmac_key = os.getenv("PRAVEX_AUDIT_HMAC_KEY")
        seal_mode = "hmac-sha256" if hmac_key else "sha256"
        with self.connection() as c:
            rows = c.execute(
                "SELECT audit_id, tenant_id, proposal_id, event_type, actor_json, payload_json, created_at, seq, prev_hash, record_hash "
                "FROM audit WHERE tenant_id=? ORDER BY seq ASC, rowid ASC",
                (tenant,),
            ).fetchall()
        prev = GENESIS_HASH
        for idx, r in enumerate(rows):
            expected_seq = idx + 1
            actual_seq = int(r[7])
            actual_prev = str(r[8] or "")
            actual_hash = str(r[9] or "")
            recomputed = _compute_audit_record_hash(
                seq=actual_seq,
                audit_id=str(r[0]),
                tenant_id=str(r[1]),
                proposal_id=r[2],
                event_type=str(r[3]),
                actor_json=str(r[4]),
                payload_json=str(r[5]),
                created_at=str(r[6]),
                prev_hash=actual_prev,
                hmac_key=hmac_key or "",
            )
            if actual_seq != expected_seq or actual_prev != prev or actual_hash != recomputed:
                return {
                    "valid": False,
                    "checked_records": idx + 1,
                    "broken_at_id": actual_seq if actual_seq > 0 else expected_seq,
                    "broken_audit_id": str(r[0]),
                    "head_hash": actual_hash,
                    "expected_hash": recomputed,
                    "scope": "local_demo_sqlite",
                    "seal_mode": seal_mode,
                }
            prev = actual_hash
        return {
            "valid": True,
            "checked_records": len(rows),
            "broken_at_id": None,
            "broken_audit_id": None,
            "head_hash": prev,
            "scope": "local_demo_sqlite",
            "seal_mode": seal_mode,
        }

    def _outbox_digest_on_conn(self, c, tenant: str) -> str:
        rows = c.execute(
            "SELECT outbox_id, proposal_id, action_type, idempotency_key, status, payload_json "
            "FROM outbox WHERE tenant_id=? ORDER BY created_at ASC, outbox_id ASC",
            (tenant,),
        ).fetchall()
        canonical = json.dumps([list(r) for r in rows], separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def outbox_digest(self, tenant: str = "tenant-demo") -> str:
        with self.connection() as c:
            return self._outbox_digest_on_conn(c, tenant)

    def _outbox_summary_on_conn(self, c, tenant: str) -> dict[str, int]:
        rows = c.execute(
            "SELECT status, COUNT(*) FROM outbox WHERE tenant_id=? GROUP BY status",
            (tenant,),
        ).fetchall()
        counts = {"SIMULATED_PENDING": 0, "UNCERTAIN": 0, "RECONCILED": 0, "FAILED": 0}
        for st, cnt in rows:
            counts[str(st)] = int(cnt)
        counts["total"] = sum(v for k, v in counts.items() if k != "total")
        return counts

    def outbox_summary(self, tenant: str = "tenant-demo") -> dict[str, int]:
        with self.connection() as c:
            return self._outbox_summary_on_conn(c, tenant)

    def reconcile_uncertain_outbox(self, tenant: str = "tenant-demo", actor: dict | None = None) -> dict:
        actor_info = actor or {"actor_id": "outbox-reconciler", "role": "system"}
        c = self.connect()
        try:
            c.execute("BEGIN IMMEDIATE")
            before_rows = c.execute(
                "SELECT status, COUNT(*) FROM outbox WHERE tenant_id=? GROUP BY status", (tenant,)
            ).fetchall()
            before_counts = {"SIMULATED_PENDING": 0, "UNCERTAIN": 0, "RECONCILED": 0, "FAILED": 0}
            for st, cnt in before_rows:
                before_counts[str(st)] = int(cnt)
            before_counts["total"] = sum(v for k, v in before_counts.items() if k != "total")

            uncertain = c.execute(
                "SELECT outbox_id FROM outbox WHERE tenant_id=? AND status='UNCERTAIN'",
                (tenant,),
            ).fetchall()
            reconciled_ids = [str(r[0]) for r in uncertain]
            if reconciled_ids:
                c.execute(
                    "UPDATE outbox SET status='SIMULATED_PENDING' WHERE tenant_id=? AND status='UNCERTAIN'",
                    (tenant,),
                )
                self._append_audit_row(
                    c,
                    tenant_id=tenant,
                    proposal_id=None,
                    event_type="OUTBOX_UNCERTAIN_RECONCILED",
                    actor=actor_info,
                    payload={"reconciled_outbox_ids": reconciled_ids, "reconciled_count": len(reconciled_ids)},
                )
            after_rows = c.execute(
                "SELECT status, COUNT(*) FROM outbox WHERE tenant_id=? GROUP BY status", (tenant,)
            ).fetchall()
            after_counts = {"SIMULATED_PENDING": 0, "UNCERTAIN": 0, "RECONCILED": 0, "FAILED": 0}
            for st, cnt in after_rows:
                after_counts[str(st)] = int(cnt)
            after_counts["total"] = sum(v for k, v in after_counts.items() if k != "total")
            c.commit()
            return {
                "status": "RECONCILED" if reconciled_ids else "CLEAN",
                "reconciled_count": len(reconciled_ids),
                "reconciled_outbox_ids": reconciled_ids,
                "before_counts": before_counts,
                "after_counts": after_counts,
            }
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    def get_approval_idempotency(self, tenant: str, idempotency_key: str) -> dict | None:
        with self.connection() as c:
            row = c.execute(
                "SELECT proposal_id, decision, response_json FROM approval_idempotency WHERE tenant_id=? AND idempotency_key=?",
                (tenant, idempotency_key),
            ).fetchone()
            if not row:
                return None
            return {
                "proposal_id": row[0],
                "decision": row[1],
                "response": json.loads(row[2]),
            }

    def save_approval_idempotency(self, tenant: str, idempotency_key: str, proposal_id: str, decision: str, response: dict):
        with self.connection() as c:
            c.execute(
                "INSERT OR IGNORE INTO approval_idempotency VALUES(?,?,?,?,?,?)",
                (tenant, idempotency_key, proposal_id, decision, json.dumps(response), now()),
            )

    def reject_proposal(
        self,
        payload: dict,
        actor: dict,
        response: dict,
        *,
        idempotency_key: str | None = None,
    ) -> dict:
        """Atomically mark proposal REJECTED, write PROPSOAL_REJECTED audit, and record idempotency."""
        c = self.connect()
        try:
            c.execute("BEGIN IMMEDIATE")
            tenant = payload["tenant_id"]
            pid = payload["proposal_id"]
            if idempotency_key:
                existing = c.execute(
                    "SELECT proposal_id, decision, response_json FROM approval_idempotency WHERE tenant_id=? AND idempotency_key=?",
                    (tenant, idempotency_key),
                ).fetchone()
                if existing:
                    c.commit()
                    if existing[0] != pid or existing[1] != "REJECT":
                        return {
                            "idempotency_conflict": True,
                            "prior_proposal_id": existing[0],
                            "prior_decision": existing[1],
                        }
                    return {**json.loads(existing[2]), "duplicate": True}

            cur = c.execute("SELECT status FROM proposals WHERE proposal_id=?", (pid,)).fetchone()
            if cur and cur[0] in {"COMMITTED", "REJECTED", "STALE"}:
                c.commit()
                return {
                    "already_finalized": True,
                    "code": "INVALID_PROPOSAL_STATE",
                    "current_status": cur[0],
                }

            payload["status"] = "REJECTED"
            c.execute(
                "UPDATE proposals SET payload_json=?,status=? WHERE proposal_id=? AND status NOT IN ('COMMITTED','REJECTED','STALE')",
                (json.dumps(payload), "REJECTED", pid),
            )
            self._append_audit_row(
                c,
                tenant_id=tenant,
                proposal_id=pid,
                event_type="PROPOSAL_REJECTED",
                actor=actor,
                payload=payload.get("approval") or {},
            )
            if idempotency_key:
                c.execute(
                    "INSERT INTO approval_idempotency VALUES(?,?,?,?,?,?)",
                    (tenant, idempotency_key, pid, "REJECT", json.dumps(response), now()),
                )
            c.commit()
            return response
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    def ingest_event(self, tenant, payload, *, extra_audit: dict | None = None):
        c = self.connect()
        try:
            c.execute("BEGIN IMMEDIATE")
            old = c.execute(
                "SELECT event_id,payload_json FROM events WHERE tenant_id=? AND idempotency_key=?",
                (tenant, payload["idempotency_key"]),
            ).fetchone()
            if old:
                old_event = json.loads(old[1])
                old_payload = dict(old_event.get("payload", {}))
                in_payload = dict(payload.get("payload", {}))
                if not in_payload.get("human_edits"):
                    old_payload.pop("human_edits", None)
                    in_payload.pop("human_edits", None)
                stored_sig = json.dumps(
                    {
                        "event_type": old_event.get("event_type"),
                        "target": old_event.get("target"),
                        "payload": old_payload,
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                )
                incoming_sig = json.dumps(
                    {
                        "event_type": payload.get("event_type"),
                        "target": payload.get("target"),
                        "payload": in_payload,
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                )
                c.commit()
                if stored_sig != incoming_sig:
                    raise ValueError("IDEMPOTENCY_CONFLICT")
                return {"duplicate": True, "event": old_event}
            event = {**payload, "event_id": str(uuid4()), "tenant_id": tenant}
            c.execute(
                "INSERT INTO events VALUES(?,?,?,?,?)",
                (event["event_id"], tenant, event["idempotency_key"], json.dumps(event), now()),
            )
            row = c.execute("SELECT state_json FROM rooftop_state WHERE tenant_id=?", (tenant,)).fetchone()
            state = json.loads(row[0])
            _project_event_onto_state(state, event)
            state["state_version"] += 1
            state["snapshot_hash"] = snapshot_hash(state)
            c.execute(
                "UPDATE rooftop_state SET state_json=?,updated_at=? WHERE tenant_id=?",
                (json.dumps(state), now(), tenant),
            )
            self._append_audit_row(
                c,
                tenant_id=tenant,
                proposal_id=None,
                event_type="EVENT_INGESTED",
                actor={"actor_id": "source-adapter", "role": "system"},
                payload=event,
            )
            if extra_audit:
                extra_payload = {"event_id": event["event_id"], **dict(extra_audit.get("payload") or {})}
                self._append_audit_row(
                    c,
                    tenant_id=tenant,
                    proposal_id=None,
                    event_type=str(extra_audit["event_type"]),
                    actor=extra_audit["actor"],
                    payload=extra_payload,
                )
            c.commit()
            return {"duplicate": False, "event": event, "state_version": state["state_version"]}
        except Exception:
            if c.in_transaction:
                c.rollback()
            raise
        finally:
            c.close()

    def _insert_outbox_intent(self, c, tenant_id: str, proposal_id: str, intent: dict, created_at: str) -> None:
        c.execute(
            "INSERT INTO outbox VALUES(?,?,?,?,?,?,?,?)",
            (
                str(uuid4()),
                tenant_id,
                proposal_id,
                intent["action_type"],
                intent["idempotency_key"],
                "SIMULATED_PENDING",
                json.dumps(intent["payload"]),
                created_at,
            ),
        )

    def commit(
        self,
        payload: dict,
        actor: dict,
        reason: str,
        *,
        idempotency_key: str | None = None,
    ):
        # State, audit, outbox intents, and idempotency share one SQLite transaction.
        # A stale abort writes audit and STALE status only — zero operational or outbox mutations.
        c = self.connect()
        try:
            c.execute("BEGIN IMMEDIATE")
            if idempotency_key:
                existing = c.execute(
                    "SELECT proposal_id, decision, response_json FROM approval_idempotency WHERE tenant_id=? AND idempotency_key=?",
                    (payload["tenant_id"], idempotency_key),
                ).fetchone()
                if existing:
                    c.commit()
                    if existing[0] != payload["proposal_id"] or existing[1] != "APPROVE":
                        return {
                            "committed": False,
                            "idempotency_conflict": True,
                            "prior_proposal_id": existing[0],
                            "prior_decision": existing[1],
                        }
                    return {**json.loads(existing[2]), "duplicate": True}

            cur_prop = c.execute(
                "SELECT status, payload_json FROM proposals WHERE proposal_id=?",
                (payload["proposal_id"],),
            ).fetchone()
            if cur_prop and cur_prop[0] in {"COMMITTED", "REJECTED", "STALE"}:
                c.commit()
                return {
                    "committed": False,
                    "already_finalized": True,
                    "code": "INVALID_PROPOSAL_STATE",
                    "current_status": cur_prop[0],
                }

            row = c.execute(
                "SELECT state_json FROM rooftop_state WHERE tenant_id=?", (payload["tenant_id"],)
            ).fetchone()
            if not row:
                raise KeyError("Tenant state not found")
            state = json.loads(row[0])
            expected = payload["read_set"]["state_version"]
            entity_mismatches = detect_read_set_mismatches(state, payload["read_set"])

            if state["state_version"] != expected or entity_mismatches:
                rej_audit = self._append_audit_row(
                    c,
                    tenant_id=payload["tenant_id"],
                    proposal_id=payload["proposal_id"],
                    event_type="STALE_COMMIT_REJECTED",
                    actor=actor,
                    payload={
                        "expected_version": expected,
                        "actual_version": state["state_version"],
                        "entity_mismatches": entity_mismatches,
                        "reason": "STALE_READ_SET",
                        "occ_code": "OCC_VERSION_MISMATCH",
                    },
                )
                payload["status"] = "STALE"
                payload["stale_actual_version"] = state["state_version"]
                payload["stale_entity_mismatches"] = entity_mismatches
                c.execute(
                    "UPDATE proposals SET payload_json=?,status=? WHERE proposal_id=? AND status NOT IN ('COMMITTED','REJECTED')",
                    (json.dumps(payload), "STALE", payload["proposal_id"]),
                )
                c.commit()
                return {
                    "committed": False,
                    "code": "STALE_READ_SET",
                    "occ_code": "OCC_VERSION_MISMATCH",
                    "expected_version": expected,
                    "actual_version": state["state_version"],
                    "entity_mismatches": entity_mismatches,
                    "rejection_audit_event_id": rej_audit["audit_id"],
                }

            # Apply proposed schedule in the same transaction as audit and outbox intents.
            before_version = state["state_version"]
            touched_technicians: set[str] = set()
            touched_bays: set[str] = set()
            if state.get("operations"):
                by_op = {a["operation_id"]: a for a in payload["actions"] if a.get("operation_id")}
                ops_by_ro: dict[str, list[dict]] = {}
                changed_ros: set[str] = set()
                for op in state["operations"]:
                    action = by_op.get(op["operation_id"])
                    if action:
                        before = (op["start_min"], op["end_min"], op["technician_id"], op["bay_id"])
                        after = (
                            action["start_min"],
                            action["end_min"],
                            action["technician_id"],
                            action["bay_id"],
                        )
                        if before != after:
                            touched_technicians.update([op["technician_id"], action["technician_id"]])
                            touched_bays.update([op["bay_id"], action["bay_id"]])
                            changed_ros.add(op["repair_order_id"])
                        op.update(
                            {
                                "start_min": action["start_min"],
                                "end_min": action["end_min"],
                                "technician_id": action["technician_id"],
                                "bay_id": action["bay_id"],
                                "status": "COMPLETED" if op.get("status") == "COMPLETED" else "SCHEDULED",
                                "version": int(op.get("version", 1)) + 1,
                            }
                        )
                    ops_by_ro.setdefault(op["repair_order_id"], []).append(op)
                for order in state["repair_orders"]:
                    ro_ops = ops_by_ro.get(order["id"], [])
                    if ro_ops:
                        order["start_min"] = min(int(x["start_min"]) for x in ro_ops)
                        order["end_min"] = max(int(x["end_min"]) for x in ro_ops)
                        last_op = max(ro_ops, key=lambda x: (int(x["end_min"]), int(x.get("seq", 0))))
                        order["technician_id"] = last_op["technician_id"]
                        order["bay_id"] = last_op["bay_id"]
                        if order.get("status") != "COMPLETED":
                            order["status"] = "SCHEDULED"
                        if order["id"] in changed_ros:
                            order["version"] = int(order.get("version", 1)) + 1
            else:
                by_ro = {a["repair_order_id"]: a for a in payload["actions"]}
                for order in state["repair_orders"]:
                    action = by_ro.get(order["id"])
                    if action:
                        before = (order["start_min"], order["end_min"], order["technician_id"], order["bay_id"])
                        after = (
                            action["start_min"],
                            action["end_min"],
                            action["technician_id"],
                            action["bay_id"],
                        )
                        if before != after:
                            touched_technicians.update([order["technician_id"], action["technician_id"]])
                            touched_bays.update([order["bay_id"], action["bay_id"]])
                        order.update(
                            {
                                "start_min": action["start_min"],
                                "end_min": action["end_min"],
                                "technician_id": action["technician_id"],
                                "bay_id": action["bay_id"],
                                "status": "SCHEDULED",
                                "version": int(order.get("version", 1)) + 1,
                            }
                        )
            for resource in state["technicians"]:
                if resource["id"] in touched_technicians:
                    resource["version"] = int(resource.get("version", 1)) + 1
            for resource in state["bays"]:
                if resource["id"] in touched_bays:
                    resource["version"] = int(resource.get("version", 1)) + 1
            state["state_version"] += 1
            state["snapshot_hash"] = snapshot_hash(state)

            ts = now()
            c.execute(
                "UPDATE rooftop_state SET state_json=?,updated_at=? WHERE tenant_id=?",
                (json.dumps(state), ts, payload["tenant_id"]),
            )
            intents = _build_outbox_intents(payload, state)
            for intent in intents:
                self._insert_outbox_intent(c, payload["tenant_id"], payload["proposal_id"], intent, ts)

            commit_audit = self._append_audit_row(
                c,
                tenant_id=payload["tenant_id"],
                proposal_id=payload["proposal_id"],
                event_type="PROPOSAL_COMMITTED",
                actor=actor,
                payload={
                    "reason": reason,
                    "before_state_version": before_version,
                    "new_state_version": state["state_version"],
                    "proposal_hash": payload["read_set"]["snapshot_hash"],
                    "verifier_version": (payload.get("verification") or {}).get("verifier_version"),
                    "outbox_intent_count": len(intents),
                    "outbox_action_types": [i["action_type"] for i in intents],
                },
                created_at=ts,
            )
            payload["status"] = "COMMITTED"
            payload["committed_state_version"] = state["state_version"]
            c.execute(
                "UPDATE proposals SET payload_json=?,status=? WHERE proposal_id=? AND status NOT IN ('COMMITTED','REJECTED')",
                (json.dumps(payload), "COMMITTED", payload["proposal_id"]),
            )
            post_outbox_digest = self._outbox_digest_on_conn(c, payload["tenant_id"])
            response = {
                "committed": True,
                "state_version": state["state_version"],
                "snapshot_hash": state["snapshot_hash"],
                "outbox_status": "SIMULATED_PENDING",
                "outbox_count": len(intents),
                "outbox_action_types": [i["action_type"] for i in intents],
                "outbox_digest": post_outbox_digest,
                "commit_audit_id": commit_audit["audit_id"],
            }
            if idempotency_key:
                c.execute(
                    "INSERT INTO approval_idempotency VALUES(?,?,?,?,?,?)",
                    (
                        payload["tenant_id"],
                        idempotency_key,
                        payload["proposal_id"],
                        "APPROVE",
                        json.dumps({"status": "COMMITTED", "proposal_id": payload["proposal_id"], **response}),
                        ts,
                    ),
                )
            c.commit()
            return response
        except Exception:
            if c.in_transaction:
                c.rollback()
            raise
        finally:
            c.close()

    def replay(self, tenant, scenario_id):
        with self.connection() as c:
            c.execute("BEGIN")
            try:
                state_row = c.execute(
                    "SELECT state_json FROM rooftop_state WHERE tenant_id=?", (tenant,)
                ).fetchone()
                if not state_row:
                    raise KeyError("Tenant state not found")
                state = json.loads(state_row[0])
                b_row = c.execute(
                    "SELECT baseline_json FROM scenario_baselines WHERE tenant_id=?", (tenant,)
                ).fetchone()
                baseline = json.loads(b_row[0]) if b_row else state
                proposals = [
                    {**json.loads(x[0]), "created_at": json.loads(x[0]).get("created_at") or x[1]}
                    for x in c.execute(
                        "SELECT payload_json, created_at FROM proposals WHERE tenant_id=? ORDER BY rowid ASC", (tenant,)
                    )
                ]
                committed_row = c.execute(
                    "SELECT payload_json FROM proposals WHERE tenant_id=? AND status='COMMITTED' ORDER BY rowid DESC LIMIT 1",
                    (tenant,),
                ).fetchone()
                committed = json.loads(committed_row[0]) if committed_row else None
                events = [
                    json.loads(x[0])
                    for x in c.execute(
                        "SELECT payload_json FROM events WHERE tenant_id=? ORDER BY rowid ASC", (tenant,)
                    )
                ]
                audits = [
                    {
                        "audit_id": x[0],
                        "event_type": x[1],
                        "actor": json.loads(x[2]),
                        "payload": json.loads(x[3]),
                        "created_at": x[4],
                        "proposal_id": x[5],
                        "seq": int(x[6]),
                        "prev_hash": x[7],
                        "record_hash": x[8],
                    }
                    for x in c.execute(
                        "SELECT audit_id,event_type,actor_json,payload_json,created_at,proposal_id,seq,prev_hash,record_hash "
                        "FROM audit WHERE tenant_id=? ORDER BY seq ASC, rowid ASC",
                        (tenant,),
                    )
                ]
                outbox = [
                    {
                        "outbox_id": x[0],
                        "proposal_id": x[1],
                        "action_type": x[2],
                        "status": x[3],
                        "payload": json.loads(x[4]),
                        "created_at": x[5],
                    }
                    for x in c.execute(
                        "SELECT outbox_id,proposal_id,action_type,status,payload_json,created_at FROM outbox WHERE tenant_id=? ORDER BY rowid ASC",
                        (tenant,),
                    )
                ]
                summary = self._outbox_summary_on_conn(c, tenant)
                return {
                    "scenario_id": scenario_id,
                    "identity_adapter": IDENTITY_ADAPTER_LABEL,
                    "state": state,
                    "_snapshot_bundle": (state, baseline, committed),
                    "proposals": proposals,
                    "events": events,
                    "audit": audits,
                    "outbox": outbox,
                    "outbox_summary": summary,
                }
            finally:
                c.commit()


def now():
    return datetime.now(timezone.utc).isoformat()
