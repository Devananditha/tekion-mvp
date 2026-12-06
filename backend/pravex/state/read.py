"""Read-only repository with version-keyed snapshot caching."""

from __future__ import annotations

import json
import time
from typing import Any

from pravex.domain.errors import EntityNotFoundError
from pravex.domain.models import (
    Bay,
    OperatingCalendar,
    Operation,
    OperationState,
    PartInventory,
    PartRequirement,
    RepairOrder,
    RooftopSnapshot,
    SupplierOffer,
    Technician,
    VehiclePhysicalState,
)
from pravex.state.db import Database, ScopedTransaction


def _parse_json(val: Any) -> Any:
    return json.loads(val) if isinstance(val, str) else val


PLANNER_STALE_S = 90.0  # a RUNNING job older than this lost its worker and may be re-claimed
PLANNER_MAX_ATTEMPTS = 3


class ReadRepository:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._snapshot_cache: dict[tuple[str, str, int], RooftopSnapshot] = {}

    def get_snapshot(self, tenant_id: str, rooftop_id: str) -> RooftopSnapshot:
        with self.db.begin_scoped(tenant_id, rooftop_id, write=False) as tx:
            return self.load_snapshot_in_tx(tx)

    def load_snapshot_in_tx(self, tx: ScopedTransaction) -> RooftopSnapshot:
        meta = tx.fetchone(
            "SELECT state_version, now_min, timezone, calendar_json FROM rooftop_meta WHERE tenant_id = %s AND rooftop_id = %s",
            (tx.tenant_id, tx.rooftop_id),
        )
        if meta is None:
            raise EntityNotFoundError(f"Rooftop {tx.tenant_id}/{tx.rooftop_id} not initialized.")

        cache_key = (tx.tenant_id, tx.rooftop_id, int(meta["state_version"]))
        cached = self._snapshot_cache.get(cache_key)
        if cached is not None:
            return cached

        calendar = OperatingCalendar.model_validate(_parse_json(meta["calendar_json"]))
        bays = tuple(
            Bay(
                bay_id=r["bay_id"],
                bay_type=r["bay_type"],
                capabilities=tuple(_parse_json(r["capabilities"])),
                max_lift_kg=int(r["max_lift_kg"]),
                online=bool(r["online"]),
                version=int(r["version"]),
            )
            for r in tx.fetchall("SELECT * FROM bay WHERE tenant_id = %s AND rooftop_id = %s ORDER BY bay_id", (tx.tenant_id, tx.rooftop_id))
        )
        techs = tuple(
            Technician(
                tech_id=r["tech_id"],
                name=r["name"],
                skills=tuple(_parse_json(r["skills"])),
                certifications=tuple(_parse_json(r["certifications"])),
                cert_valid_until_min=int(r["cert_valid_until_min"]),
                available_from=int(r["available_from"]),
                available_to=int(r["available_to"]),
                version=int(r["version"]),
            )
            for r in tx.fetchall("SELECT * FROM technician WHERE tenant_id = %s AND rooftop_id = %s ORDER BY tech_id", (tx.tenant_id, tx.rooftop_id))
        )
        parts = tuple(
            PartInventory(
                part_id=r["part_id"],
                qty_on_hand=int(r["qty_on_hand"]),
                qty_reserved=int(r["qty_reserved"]),
                fitment_verified=bool(r["fitment_verified"]),
                ready_at_min=int(r["ready_at_min"]),
                quote_fresh=bool(r["quote_fresh"]),
                version=int(r["version"]),
            )
            for r in tx.fetchall("SELECT * FROM part_inventory WHERE tenant_id = %s AND rooftop_id = %s ORDER BY part_id", (tx.tenant_id, tx.rooftop_id))
        )
        ros = tuple(
            RepairOrder(
                ro_id=r["ro_id"],
                vehicle_token=r["vehicle_token"],
                promise_min=int(r["promise_min"]),
                status=r["status"],
                priority=int(r["priority"]),
                gross_contribution_usd=float(r["gross_contribution_usd"]),
                lateness_penalty_usd_per_min=float(r["lateness_penalty_usd_per_min"]),
                vehicle_state=VehiclePhysicalState(r["vehicle_state"]),
                immobilised_bay_id=r["immobilised_bay_id"],
                telemetry_fresh=bool(r["telemetry_fresh"]),
                concern=r.get("concern"),
                vehicle_asset_id=r.get("vehicle_asset_id"),
                vehicle_label=r.get("vehicle_label"),
                version=int(r["version"]),
            )
            for r in tx.fetchall("SELECT * FROM repair_order WHERE tenant_id = %s AND rooftop_id = %s ORDER BY ro_id", (tx.tenant_id, tx.rooftop_id))
        )
        ops = tuple(
            Operation(
                op_id=r["op_id"],
                ro_id=r["ro_id"],
                duration_min=int(r["duration_min"]),
                required_skill=r["required_skill"],
                required_cert=r["required_cert"],
                required_bay_capability=r["required_bay_capability"],
                vehicle_weight_kg=int(r["vehicle_weight_kg"]),
                start_min=int(r["start_min"]) if r["start_min"] is not None else None,
                end_min=int(r["end_min"]) if r["end_min"] is not None else None,
                bay_id=r["bay_id"],
                tech_id=r["tech_id"],
                state=OperationState(r["state"]),
                depends_on=tuple(_parse_json(r["depends_on"])),
                required_parts=tuple(PartRequirement.model_validate(pr) for pr in _parse_json(r["required_parts"])),
                operation_code=r.get("operation_code"),
                description=r.get("description"),
                finding=r.get("finding"),
                component_ids=tuple(_parse_json(r.get("component_ids") or "[]")),
                mapping_state=r.get("mapping_state") or "UNRESOLVED",
                mapping_system=r.get("mapping_system"),
                mapping_evidence=r.get("mapping_evidence"),
                version=int(r["version"]),
            )
            for r in tx.fetchall("SELECT * FROM operation WHERE tenant_id = %s AND rooftop_id = %s ORDER BY op_id", (tx.tenant_id, tx.rooftop_id))
        )
        offers = tuple(
            SupplierOffer(
                offer_id=r["offer_id"],
                supplier_id=r["supplier_id"],
                part_id=r["part_id"],
                qty_available=int(r["qty_available"]),
                fitment_verified=bool(r["fitment_verified"]),
                quote_fresh=bool(r["quote_fresh"]),
                geo_reachable=bool(r["geo_reachable"]),
                receiving_feasible=bool(r["receiving_feasible"]),
                unit_price_usd=float(r["unit_price_usd"]),
                freight_usd=float(r["freight_usd"]),
                eta_p50_min=int(r["eta_p50_min"]),
                eta_p90_min=int(r["eta_p90_min"]),
                version=int(r["version"]),
            )
            for r in tx.fetchall("SELECT * FROM supplier_offer WHERE tenant_id = %s AND rooftop_id = %s ORDER BY offer_id", (tx.tenant_id, tx.rooftop_id))
        )

        snap = RooftopSnapshot(
            tenant_id=tx.tenant_id,
            rooftop_id=tx.rooftop_id,
            state_version=int(meta["state_version"]),
            now_min=int(meta["now_min"]),
            timezone=meta["timezone"],
            calendar=calendar,
            bays=bays,
            technicians=techs,
            parts=parts,
            repair_orders=ros,
            operations=ops,
            supplier_offers=offers,
        )
        self._snapshot_cache[cache_key] = snap
        return snap

    def list_audit_rows(self, tenant_id: str, rooftop_id: str) -> list[dict[str, Any]]:
        with self.db.begin_scoped(tenant_id, rooftop_id, write=False) as tx:
            return tx.fetchall(
                "SELECT seq, tenant_id, rooftop_id, kind, payload, prev_hash, row_hash, at FROM audit_log WHERE tenant_id = %s AND rooftop_id = %s ORDER BY seq ASC",
                (tenant_id, rooftop_id),
            )

    def list_outbox_rows(self, tenant_id: str, rooftop_id: str) -> list[dict[str, Any]]:
        with self.db.begin_scoped(tenant_id, rooftop_id, write=False) as tx:
            return tx.fetchall("SELECT * FROM outbox WHERE tenant_id = %s AND rooftop_id = %s ORDER BY outbox_id ASC", (tenant_id, rooftop_id))

    def list_pnl_statements(self, tenant_id: str, rooftop_id: str | None = None) -> list[dict[str, Any]]:
        if rooftop_id is not None:
            with self.db.begin_scoped(tenant_id, rooftop_id, write=False) as tx:
                rows = tx.fetchall(
                    "SELECT pnl_id, tenant_id, rooftop_id, currency, payload, recorded_at "
                    "FROM pnl_statement WHERE tenant_id = %s AND rooftop_id = %s ORDER BY recorded_at ASC",
                    (tenant_id, rooftop_id),
                )
        else:
            with self.db.begin_scoped(tenant_id, "*", write=False) as tx:
                rows = tx.fetchall(
                    "SELECT pnl_id, tenant_id, rooftop_id, currency, payload, recorded_at FROM pnl_statement WHERE tenant_id = %s ORDER BY recorded_at ASC",
                    (tenant_id,),
                )
        for r in rows:
            r["payload"] = _parse_json(r["payload"])
        return rows

    # ----- read models: replay, value ledger -----
    def get_proposal_row(self, tenant_id: str, rooftop_id: str, proposal_id: str) -> dict[str, Any] | None:
        with self.db.begin_scoped(tenant_id, rooftop_id, write=False) as tx:
            row = tx.fetchone("SELECT * FROM proposal WHERE tenant_id = %s AND rooftop_id = %s AND proposal_id = %s", (tenant_id, rooftop_id, proposal_id))
        if row is None:
            return None
        for k in ("actions", "read_set", "source_events", "verification", "commit_result"):
            if row.get(k) is not None:
                row[k] = _parse_json(row[k])
        return row

    def list_approvals(self, tenant_id: str, rooftop_id: str, proposal_id: str) -> list[dict[str, Any]]:
        with self.db.begin_scoped(tenant_id, rooftop_id, write=False) as tx:
            return tx.fetchall(
                "SELECT actor_id, actor_role, reason, proposal_hash, approved_at FROM approval WHERE tenant_id = %s AND rooftop_id = %s AND proposal_id = %s",
                (tenant_id, rooftop_id, proposal_id),
            )

    def list_recovery_runs(self, tenant_id: str, rooftop_id: str, proposal_id: str | None = None) -> list[dict[str, Any]]:
        with self.db.begin_scoped(tenant_id, rooftop_id, write=False) as tx:
            if proposal_id is None:
                rows = tx.fetchall("SELECT * FROM recovery_run WHERE tenant_id = %s AND rooftop_id = %s ORDER BY created_at ASC", (tenant_id, rooftop_id))
            else:
                rows = tx.fetchall(
                    "SELECT * FROM recovery_run WHERE tenant_id = %s AND rooftop_id = %s AND proposal_id = %s ORDER BY created_at ASC",
                    (tenant_id, rooftop_id, proposal_id),
                )
        for r in rows:
            r["payload"] = _parse_json(r["payload"])
        return rows

    def proposal_statuses(self, tenant_id: str, rooftop_id: str) -> dict[str, str]:
        with self.db.begin_scoped(tenant_id, rooftop_id, write=False) as tx:
            rows = tx.fetchall("SELECT proposal_id, status FROM proposal WHERE tenant_id = %s AND rooftop_id = %s", (tenant_id, rooftop_id))
        return {str(r["proposal_id"]): str(r["status"]) for r in rows}

    # ----- read models: dashboard -----
    # ----- planner job queue -----
    def get_planner_job(self, tenant_id: str, rooftop_id: str, job_id: str) -> dict[str, Any] | None:
        with self.db.begin_scoped(tenant_id, rooftop_id, write=False) as tx:
            r = tx.fetchone(
                "SELECT job_id, kind, budget_s, requested_by_json, status, worker_id, attempts, created_s, started_s, finished_s, result_json, error "
                "FROM planner_job WHERE tenant_id = %s AND rooftop_id = %s AND job_id = %s",
                (tenant_id, rooftop_id, job_id),
            )
            ahead = None
            if r is not None and r["status"] == "QUEUED":
                a = tx.fetchone(
                    "SELECT count(*) AS n FROM planner_job WHERE tenant_id = %s AND rooftop_id = %s AND status = 'QUEUED' AND created_s < %s",
                    (tenant_id, rooftop_id, r["created_s"]),
                )
                ahead = int(a["n"]) if a else 0
        if r is None:
            return None
        r["requested_by"] = _parse_json(r.pop("requested_by_json"))
        r["result"] = _parse_json(r.pop("result_json")) if r.get("result_json") is not None else None
        r["queued_ahead_here"] = ahead
        # a job whose worker died three times is never claimed again (crash-only workers): report it as failed
        if r["status"] == "RUNNING" and int(r["attempts"]) >= PLANNER_MAX_ATTEMPTS and (r["started_s"] or 0) < time.time() - PLANNER_STALE_S:
            r["status"], r["error"] = "FAILED", f"the planner worker stopped {r['attempts']} times on this job"
        return r

    # ----- Promise Quote calibration -----
    def get_quote_calibration(self, tenant_id: str, rooftop_id: str) -> dict[str, Any] | None:
        with self.db.begin_scoped(tenant_id, rooftop_id, write=False) as tx:
            r = tx.fetchone(
                "SELECT mapping_json, history_quotes, fitted_at FROM quote_calibration WHERE tenant_id = %s AND rooftop_id = %s", (tenant_id, rooftop_id)
            )
        if r is None:
            return None
        return {
            "mapping": {float(k): float(v) for k, v in _parse_json(r["mapping_json"]).items()},
            "history_quotes": int(r["history_quotes"]),
            "fitted_at": r["fitted_at"],
        }

    # ----- Promise Network -----
    def list_group(self, tenant_id: str, rooftop_id: str) -> list[dict[str, Any]]:
        """This rooftop's dealer group (itself first), or [] when it has not joined one."""
        with self.db.begin_scoped(tenant_id, rooftop_id, write=False) as tx:
            me = tx.fetchone("SELECT group_id FROM dealer_group_member WHERE tenant_id = %s AND rooftop_id = %s", (tenant_id, rooftop_id))
            if me is None:
                return []
            rows = tx.fetchall(
                "SELECT rooftop_id, group_id, display_name, lat, lon, shares_capacity FROM dealer_group_member WHERE tenant_id = %s AND group_id = %s ORDER BY rooftop_id",
                (tenant_id, me["group_id"]),
            )
        for r in rows:
            r["shares_capacity"] = bool(r["shares_capacity"])
        return sorted(rows, key=lambda r: r["rooftop_id"] != rooftop_id)

    def list_disruption_events(self, tenant_id: str, rooftop_id: str, limit: int = 50) -> list[dict[str, Any]]:
        with self.db.begin_scoped(tenant_id, rooftop_id, write=False) as tx:
            rows = tx.fetchall(
                "SELECT event_id, payload, ingested_at FROM disruption_event WHERE tenant_id = %s AND rooftop_id = %s ORDER BY ingested_at DESC LIMIT %s",
                (tenant_id, rooftop_id, limit),
            )
        for r in rows:
            r["payload"] = _parse_json(r["payload"])
        return rows
