"""Kernel-private write repository. Forbidden to all non-kernel modules via import-linter."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from pravex.domain.errors import EntityNotFoundError
from pravex.domain.events import DisruptionEvent
from pravex.domain.models import Operation, RepairOrder, RooftopSnapshot
from pravex.domain.proposals import (
    Action,
    ActionType,
    ApprovalInput,
    CommitResult,
    OutboxStatus,
    Proposal,
    ProposalStatus,
    ReadSetEntry,
    VerificationReport,
)
from pravex.state.db import ScopedTransaction


def _dumps(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


class KernelWriteRepository:
    def seed_snapshot(self, tx: ScopedTransaction, snap: RooftopSnapshot) -> None:
        tx.execute("DELETE FROM rooftop_meta WHERE tenant_id = %s AND rooftop_id = %s", (snap.tenant_id, snap.rooftop_id))
        for tbl in ("bay", "technician", "part_inventory", "part_reservation", "repair_order", "operation", "supplier_offer"):
            tx.execute(f"DELETE FROM {tbl} WHERE tenant_id = %s AND rooftop_id = %s", (snap.tenant_id, snap.rooftop_id))
        tx.execute(
            "INSERT INTO rooftop_meta (tenant_id, rooftop_id, state_version, now_min, timezone, calendar_json) VALUES (%s, %s, %s, %s, %s, %s)",
            (snap.tenant_id, snap.rooftop_id, snap.state_version, snap.now_min, snap.timezone, _dumps(snap.calendar.model_dump(mode="json"))),
        )
        for b in snap.bays:
            tx.execute(
                "INSERT INTO bay (tenant_id, rooftop_id, bay_id, version, bay_type, capabilities, max_lift_kg, online) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (snap.tenant_id, snap.rooftop_id, b.bay_id, b.version, b.bay_type, _dumps(list(b.capabilities)), b.max_lift_kg, bool(b.online)),
            )
        for t in snap.technicians:
            tx.execute(
                "INSERT INTO technician (tenant_id, rooftop_id, tech_id, version, name, skills, certifications, cert_valid_until_min, available_from, available_to) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    snap.tenant_id,
                    snap.rooftop_id,
                    t.tech_id,
                    t.version,
                    t.name,
                    _dumps(list(t.skills)),
                    _dumps(list(t.certifications)),
                    t.cert_valid_until_min,
                    t.available_from,
                    t.available_to,
                ),
            )
        for p in snap.parts:
            tx.execute(
                "INSERT INTO part_inventory (tenant_id, rooftop_id, part_id, version, qty_on_hand, qty_reserved, fitment_verified, ready_at_min, quote_fresh) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    snap.tenant_id,
                    snap.rooftop_id,
                    p.part_id,
                    p.version,
                    p.qty_on_hand,
                    p.qty_reserved,
                    bool(p.fitment_verified),
                    p.ready_at_min,
                    bool(p.quote_fresh),
                ),
            )
        for r in snap.repair_orders:
            self._insert_ro(tx, snap.tenant_id, snap.rooftop_id, r)
        for o in snap.operations:
            self._insert_op(tx, snap.tenant_id, snap.rooftop_id, o)
        for s in snap.supplier_offers:
            tx.execute(
                "INSERT INTO supplier_offer (tenant_id, rooftop_id, offer_id, version, supplier_id, part_id, qty_available, fitment_verified, quote_fresh, geo_reachable, receiving_feasible, unit_price_usd, freight_usd, eta_p50_min, eta_p90_min) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    snap.tenant_id,
                    snap.rooftop_id,
                    s.offer_id,
                    s.version,
                    s.supplier_id,
                    s.part_id,
                    s.qty_available,
                    bool(s.fitment_verified),
                    bool(s.quote_fresh),
                    bool(s.geo_reachable),
                    bool(s.receiving_feasible),
                    s.unit_price_usd,
                    s.freight_usd,
                    s.eta_p50_min,
                    s.eta_p90_min,
                ),
            )

    def append_disruption_event(self, tx: ScopedTransaction, event: DisruptionEvent) -> bool:
        existing = tx.fetchone(
            "SELECT event_id FROM disruption_event WHERE tenant_id = %s AND rooftop_id = %s AND idempotency_key = %s",
            (event.tenant_id, event.rooftop_id, event.idempotency_key),
        )
        if existing is not None:
            return False
        tx.execute(
            "INSERT INTO disruption_event (event_id, tenant_id, rooftop_id, idempotency_key, payload, ingested_at) VALUES (%s, %s, %s, %s, %s, %s)",
            (event.event_id, event.tenant_id, event.rooftop_id, event.idempotency_key, _dumps(event.model_dump(mode="json")), datetime.now(UTC).isoformat()),
        )
        return True

    def save_new_proposal(self, tx: ScopedTransaction, p: Proposal, report: VerificationReport | None) -> Proposal:
        existing = tx.fetchone(
            "SELECT * FROM proposal WHERE tenant_id = %s AND rooftop_id = %s AND idempotency_key = %s", (p.tenant_id, p.rooftop_id, p.idempotency_key)
        )
        if existing is not None:
            return self._row_to_proposal(existing)
        tx.execute(
            "INSERT INTO proposal (proposal_id, tenant_id, rooftop_id, proposer_id, policy_version, proposal_hash, actions, read_set, read_set_hash, source_events, verification, expires_at, status, solver_status, idempotency_key) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                str(p.proposal_id),
                p.tenant_id,
                p.rooftop_id,
                p.proposer_id,
                p.policy_version,
                p.proposal_hash(),
                _dumps([a.model_dump(mode="json") for a in p.actions]),
                _dumps([r.model_dump(mode="json") for r in p.read_set]),
                p.read_set_hash(),
                _dumps(list(p.source_event_ids)),
                _dumps(report.model_dump(mode="json")) if report else None,
                p.expires_at.isoformat(),
                p.status.value,
                p.solver_status,
                p.idempotency_key,
            ),
        )
        return p

    def load_proposal(self, tx: ScopedTransaction, proposal_id: UUID) -> tuple[Proposal, CommitResult | None]:
        row = tx.fetchone(
            "SELECT * FROM proposal WHERE proposal_id = %s AND tenant_id = %s AND rooftop_id = %s", (str(proposal_id), tx.tenant_id, tx.rooftop_id)
        )
        if row is None:
            raise EntityNotFoundError(f"Proposal {proposal_id} not found in scope.")
        stored_res = (
            CommitResult.model_validate(json.loads(row["commit_result"]) if isinstance(row["commit_result"], str) else row["commit_result"])
            if row["commit_result"]
            else None
        )
        return self._row_to_proposal(row), stored_res

    def update_proposal_outcome(
        self, tx: ScopedTransaction, proposal_id: UUID, status: ProposalStatus, report: VerificationReport | None, result: CommitResult
    ) -> None:
        tx.execute(
            "UPDATE proposal SET status = %s, verification = %s, commit_result = %s WHERE proposal_id = %s AND tenant_id = %s AND rooftop_id = %s",
            (
                status.value,
                _dumps(report.model_dump(mode="json")) if report else None,
                _dumps(result.model_dump(mode="json")),
                str(proposal_id),
                tx.tenant_id,
                tx.rooftop_id,
            ),
        )

    def record_approval(self, tx: ScopedTransaction, proposal_id: UUID, approval: ApprovalInput) -> None:
        tx.execute(
            "INSERT INTO approval (approval_id, proposal_id, tenant_id, rooftop_id, actor_id, actor_role, reason, proposal_hash, approved_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                str(uuid4()),
                str(proposal_id),
                tx.tenant_id,
                tx.rooftop_id,
                approval.actor_id,
                approval.actor_role,
                approval.reason,
                approval.proposal_hash,
                approval.approved_at.isoformat(),
            ),
        )

    def batch_version_diff(self, tx: ScopedTransaction, read_set: tuple[ReadSetEntry, ...]) -> list[str]:
        table_map = {
            "bay": ("bay", "bay_id"),
            "tech": ("technician", "tech_id"),
            "part": ("part_inventory", "part_id"),
            "ro": ("repair_order", "ro_id"),
            "op": ("operation", "op_id"),
            "offer": ("supplier_offer", "offer_id"),
        }
        stale: list[str] = []
        grouped: dict[str, list[tuple[str, int, str]]] = {}
        for entry in read_set:
            if ":" not in entry.entity_key:
                stale.append(entry.entity_key)
                continue
            prefix, eid = entry.entity_key.split(":", 1)
            if prefix == "calendar":
                meta = tx.fetchone("SELECT calendar_json FROM rooftop_meta WHERE tenant_id = %s AND rooftop_id = %s", (tx.tenant_id, tx.rooftop_id))
                cal_raw = meta["calendar_json"] if meta else None
                cal = json.loads(cal_raw) if isinstance(cal_raw, str) else cal_raw
                cal_ver = int(cal.get("version", -1)) if isinstance(cal, dict) else -1
                if cal_ver != entry.version:
                    stale.append(entry.entity_key)
                continue
            if prefix not in table_map:
                stale.append(entry.entity_key)
                continue
            grouped.setdefault(prefix, []).append((eid, entry.version, entry.entity_key))

        for prefix, items in grouped.items():
            tbl, id_col = table_map[prefix]
            placeholders = ", ".join(["%s"] * len(items))
            rows = tx.fetchall(
                f"SELECT {id_col} AS eid, version FROM {tbl} WHERE tenant_id = %s AND rooftop_id = %s AND {id_col} IN ({placeholders})",
                (tx.tenant_id, tx.rooftop_id, *(i[0] for i in items)),
            )
            live = {r["eid"]: int(r["version"]) for r in rows}
            for eid, expected_ver, full_key in items:
                if live.get(eid) != expected_ver:
                    stale.append(full_key)
        return sorted(stale)

    def apply_actions(self, tx: ScopedTransaction, proposal_id: UUID, actions: tuple[Action, ...]) -> tuple[int, list[dict[str, Any]]]:
        changes: list[dict[str, Any]] = []
        touched_bays: set[str] = set()
        touched_techs: set[str] = set()
        for action in actions:
            if action.action_type == ActionType.RESCHEDULE_OPERATION and action.op_id:
                tx.execute(
                    "UPDATE operation SET start_min = %s, end_min = %s, bay_id = %s, tech_id = %s, version = version + 1 WHERE tenant_id = %s AND rooftop_id = %s AND op_id = %s",
                    (action.start_min, action.end_min, action.bay_id, action.tech_id, tx.tenant_id, tx.rooftop_id, action.op_id),
                )
                if action.bay_id:
                    touched_bays.add(action.bay_id)
                if action.tech_id:
                    touched_techs.add(action.tech_id)
                changes.append(action.model_dump(mode="json"))
            elif action.action_type == ActionType.DEFER_OPERATION and action.op_id:
                tx.execute(
                    "UPDATE operation SET start_min = NULL, end_min = NULL, bay_id = NULL, tech_id = NULL, version = version + 1 WHERE tenant_id = %s AND rooftop_id = %s AND op_id = %s",
                    (tx.tenant_id, tx.rooftop_id, action.op_id),
                )
                changes.append(action.model_dump(mode="json"))
            elif action.action_type == ActionType.HOLD_PART and action.part_id:
                qty = action.qty or 1
                tx.execute(
                    "UPDATE part_inventory SET qty_reserved = qty_reserved + %s, version = version + 1 WHERE tenant_id = %s AND rooftop_id = %s AND part_id = %s",
                    (qty, tx.tenant_id, tx.rooftop_id, action.part_id),
                )
                tx.execute(
                    "INSERT INTO part_reservation (reservation_id, tenant_id, rooftop_id, part_id, ro_id, proposal_id, qty, expires_at, status) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'ACTIVE')",
                    (
                        str(uuid4()),
                        tx.tenant_id,
                        tx.rooftop_id,
                        action.part_id,
                        action.ro_id or "UNSPECIFIED",
                        str(proposal_id),
                        qty,
                        (datetime.now(UTC) + timedelta(hours=4)).isoformat(),
                    ),
                )
                changes.append(action.model_dump(mode="json"))
            elif action.action_type == ActionType.SELECT_SUPPLIER_OFFER and action.offer_id:
                offer = tx.fetchone(
                    "SELECT part_id, eta_p50_min, eta_p90_min FROM supplier_offer WHERE tenant_id = %s AND rooftop_id = %s AND offer_id = %s",
                    (tx.tenant_id, tx.rooftop_id, action.offer_id),
                )
                if offer:
                    tx.execute(
                        "UPDATE part_inventory SET ready_at_min = %s, version = version + 1 WHERE tenant_id = %s AND rooftop_id = %s AND part_id = %s",
                        (int(offer["eta_p90_min"]), tx.tenant_id, tx.rooftop_id, offer["part_id"]),
                    )
                    # the jobs that need the part now wait for the selected supply, not the old quote
                    self._set_part_eta_on_pending_ops(tx, str(offer["part_id"]), int(offer["eta_p50_min"]), int(offer["eta_p90_min"]))
                changes.append(action.model_dump(mode="json"))
            elif action.action_type == ActionType.UPDATE_PROMISE_DRAFT and action.ro_id and action.revised_promise_min is not None:
                tx.execute(
                    "UPDATE repair_order SET promise_min = %s, version = version + 1 WHERE tenant_id = %s AND rooftop_id = %s AND ro_id = %s",
                    (action.revised_promise_min, tx.tenant_id, tx.rooftop_id, action.ro_id),
                )
                changes.append(action.model_dump(mode="json"))
            elif action.action_type == ActionType.AUTHORISE_VEHICLE_MOVE and action.ro_id:
                tx.execute(
                    "UPDATE repair_order SET vehicle_state = 'MOBILE', version = version + 1 WHERE tenant_id = %s AND rooftop_id = %s AND ro_id = %s",
                    (tx.tenant_id, tx.rooftop_id, action.ro_id),
                )
                changes.append(action.model_dump(mode="json"))

        for bay_id in sorted(touched_bays):
            tx.execute("UPDATE bay SET version = version + 1 WHERE tenant_id = %s AND rooftop_id = %s AND bay_id = %s", (tx.tenant_id, tx.rooftop_id, bay_id))
        for tech_id in sorted(touched_techs):
            tx.execute(
                "UPDATE technician SET version = version + 1 WHERE tenant_id = %s AND rooftop_id = %s AND tech_id = %s", (tx.tenant_id, tx.rooftop_id, tech_id)
            )

        tx.execute("UPDATE rooftop_meta SET state_version = state_version + 1 WHERE tenant_id = %s AND rooftop_id = %s", (tx.tenant_id, tx.rooftop_id))
        meta = tx.fetchone("SELECT state_version FROM rooftop_meta WHERE tenant_id = %s AND rooftop_id = %s", (tx.tenant_id, tx.rooftop_id))
        if meta is None:
            raise EntityNotFoundError("Rooftop metadata vanished inside the commit transaction.")
        return int(meta["state_version"]), changes

    def enqueue_outbox(self, tx: ScopedTransaction, proposal: Proposal) -> tuple[UUID, ...]:
        outbox_ids: list[UUID] = []
        for idx, action in enumerate(proposal.actions):
            oid = uuid4()
            idem_key = f"{proposal.tenant_id}:{proposal.rooftop_id}:{proposal.proposal_id}:{idx}"
            tx.execute(
                "INSERT INTO outbox (outbox_id, proposal_id, tenant_id, rooftop_id, action_type, payload, idempotency_key, status, attempts) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 0)",
                (
                    str(oid),
                    str(proposal.proposal_id),
                    proposal.tenant_id,
                    proposal.rooftop_id,
                    action.action_type.value,
                    _dumps(action.model_dump(mode="json")),
                    idem_key,
                    OutboxStatus.PENDING.value,
                ),
            )
            outbox_ids.append(oid)
        return tuple(outbox_ids)

    def _row_to_proposal(self, row: dict[str, Any]) -> Proposal:
        actions_raw = json.loads(row["actions"]) if isinstance(row["actions"], str) else row["actions"]
        rs_raw = json.loads(row["read_set"]) if isinstance(row["read_set"], str) else row["read_set"]
        ev_raw = json.loads(row["source_events"]) if isinstance(row["source_events"], str) else row["source_events"]
        return Proposal(
            proposal_id=UUID(row["proposal_id"]),
            tenant_id=row["tenant_id"],
            rooftop_id=row["rooftop_id"],
            proposer_id=row["proposer_id"],
            idempotency_key=row["idempotency_key"],
            policy_version=row["policy_version"],
            source_event_ids=tuple(ev_raw),
            read_set=tuple(ReadSetEntry.model_validate(x) for x in rs_raw),
            actions=tuple(Action.model_validate(x) for x in actions_raw),
            expires_at=datetime.fromisoformat(row["expires_at"]),
            status=ProposalStatus(row["status"]),
            solver_status=row["solver_status"],
        )

    def save_pnl_statement(self, tx: ScopedTransaction, currency: str, payload: dict[str, Any]) -> str:
        pnl_id = str(uuid4())
        tx.execute(
            "INSERT INTO pnl_statement (pnl_id, tenant_id, rooftop_id, currency, payload, recorded_at) VALUES (%s, %s, %s, %s, %s, %s)",
            (pnl_id, tx.tenant_id, tx.rooftop_id, currency, _dumps(payload), datetime.now(UTC).isoformat()),
        )
        return pnl_id

    def save_recovery_run(self, tx: ScopedTransaction, run_id: str, proposal_id: str | None, state_version: int, planner: str, payload: dict[str, Any]) -> None:
        tx.execute(
            "INSERT INTO recovery_run (run_id, tenant_id, rooftop_id, proposal_id, state_version, planner, payload, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (run_id, tx.tenant_id, tx.rooftop_id, proposal_id, state_version, planner, _dumps(payload), datetime.now(UTC).isoformat()),
        )

    def apply_source_update(self, tx: ScopedTransaction, op_id: str, fields: dict[str, Any]) -> int:
        """DMS-sourced change to an operation's repair semantics (finding / binding). Bumps versions."""
        allowed = ("finding", "description", "operation_code", "component_ids", "mapping_state", "mapping_system", "mapping_evidence")
        cols: list[str] = []
        vals: list[Any] = []
        for k, v in fields.items():
            if k not in allowed:
                raise ValueError(f"field {k} is not source-updatable")
            cols.append(f"{k} = %s")
            vals.append(_dumps(list(v)) if k == "component_ids" else v)
        tx.execute(
            f"UPDATE operation SET {', '.join(cols)}, version = version + 1 WHERE tenant_id = %s AND rooftop_id = %s AND op_id = %s",
            (*vals, tx.tenant_id, tx.rooftop_id, op_id),
        )
        tx.execute("UPDATE rooftop_meta SET state_version = state_version + 1 WHERE tenant_id = %s AND rooftop_id = %s", (tx.tenant_id, tx.rooftop_id))
        meta = tx.fetchone("SELECT state_version FROM rooftop_meta WHERE tenant_id = %s AND rooftop_id = %s", (tx.tenant_id, tx.rooftop_id))
        if meta is None:
            raise EntityNotFoundError("Rooftop metadata missing.")
        return int(meta["state_version"])

    def _set_part_eta_on_pending_ops(self, tx: ScopedTransaction, part_id: str, eta_p50_min: int, eta_p90_min: int) -> int:
        rows = tx.fetchall(
            "SELECT op_id, required_parts FROM operation WHERE tenant_id = %s AND rooftop_id = %s AND state = %s",
            (tx.tenant_id, tx.rooftop_id, "PENDING"),
        )
        touched = 0
        for r in rows:
            reqs = json.loads(r["required_parts"]) if isinstance(r["required_parts"], str) else list(r["required_parts"] or [])
            changed = False
            for q in reqs:
                if q.get("part_id") == part_id:
                    q["eta_p50_min"], q["eta_p90_min"] = int(eta_p50_min), int(eta_p90_min)
                    changed = True
            if changed:
                touched += 1
                tx.execute(
                    "UPDATE operation SET required_parts = %s, version = version + 1 WHERE tenant_id = %s AND rooftop_id = %s AND op_id = %s",
                    (_dumps(reqs), tx.tenant_id, tx.rooftop_id, r["op_id"]),
                )
        return touched

    def apply_part_eta(self, tx: ScopedTransaction, part_id: str, eta_p50_min: int, eta_p90_min: int) -> int:
        """Mirror a confirmed supplier ETA into every pending job that needs the part and the inventory row."""
        touched = self._set_part_eta_on_pending_ops(tx, part_id, eta_p50_min, eta_p90_min)
        inv = tx.fetchone(
            "SELECT part_id FROM part_inventory WHERE tenant_id = %s AND rooftop_id = %s AND part_id = %s", (tx.tenant_id, tx.rooftop_id, part_id)
        )
        if inv is not None:
            tx.execute(
                "UPDATE part_inventory SET ready_at_min = %s, version = version + 1 WHERE tenant_id = %s AND rooftop_id = %s AND part_id = %s",
                (int(eta_p90_min), tx.tenant_id, tx.rooftop_id, part_id),
            )
        if touched == 0 and inv is None:
            raise EntityNotFoundError(f"Part {part_id} is not used by any open job at this rooftop.")
        tx.execute("UPDATE rooftop_meta SET state_version = state_version + 1 WHERE tenant_id = %s AND rooftop_id = %s", (tx.tenant_id, tx.rooftop_id))
        meta = tx.fetchone("SELECT state_version FROM rooftop_meta WHERE tenant_id = %s AND rooftop_id = %s", (tx.tenant_id, tx.rooftop_id))
        if meta is None:
            raise EntityNotFoundError("Rooftop metadata missing.")
        return int(meta["state_version"])

    # ----- DMS-synced customer appointment and job completion (the DMS is authoritative)
    def _insert_ro(self, tx: ScopedTransaction, tenant_id: str, rooftop_id: str, r: RepairOrder) -> None:
        tx.execute(
            "INSERT INTO repair_order (tenant_id, rooftop_id, ro_id, version, vehicle_token, promise_min, status, priority, gross_contribution_usd, lateness_penalty_usd_per_min, vehicle_state, immobilised_bay_id, telemetry_fresh, concern, vehicle_asset_id, vehicle_label) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                tenant_id,
                rooftop_id,
                r.ro_id,
                r.version,
                r.vehicle_token,
                r.promise_min,
                r.status,
                r.priority,
                r.gross_contribution_usd,
                r.lateness_penalty_usd_per_min,
                r.vehicle_state.value,
                r.immobilised_bay_id,
                bool(r.telemetry_fresh),
                r.concern,
                r.vehicle_asset_id,
                r.vehicle_label,
            ),
        )

    def _insert_op(self, tx: ScopedTransaction, tenant_id: str, rooftop_id: str, o: Operation) -> None:
        tx.execute(
            "INSERT INTO operation (tenant_id, rooftop_id, op_id, ro_id, version, duration_min, required_skill, required_cert, required_bay_capability, vehicle_weight_kg, start_min, end_min, bay_id, tech_id, state, depends_on, required_parts, operation_code, description, finding, component_ids, mapping_state, mapping_system, mapping_evidence) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                tenant_id,
                rooftop_id,
                o.op_id,
                o.ro_id,
                o.version,
                o.duration_min,
                o.required_skill,
                o.required_cert,
                o.required_bay_capability,
                o.vehicle_weight_kg,
                o.start_min,
                o.end_min,
                o.bay_id,
                o.tech_id,
                o.state.value,
                _dumps(list(o.depends_on)),
                _dumps([pr.model_dump(mode="json") for pr in o.required_parts]),
                o.operation_code,
                o.description,
                o.finding,
                _dumps(list(o.component_ids)),
                o.mapping_state,
                o.mapping_system,
                o.mapping_evidence,
            ),
        )

    def _bump_state(self, tx: ScopedTransaction) -> int:
        tx.execute("UPDATE rooftop_meta SET state_version = state_version + 1 WHERE tenant_id = %s AND rooftop_id = %s", (tx.tenant_id, tx.rooftop_id))
        meta = tx.fetchone("SELECT state_version FROM rooftop_meta WHERE tenant_id = %s AND rooftop_id = %s", (tx.tenant_id, tx.rooftop_id))
        if meta is None:
            raise EntityNotFoundError("Rooftop metadata missing.")
        return int(meta["state_version"])

    def insert_appointment(self, tx: ScopedTransaction, ro: RepairOrder, ops: list[Operation]) -> int:
        self._insert_ro(tx, tx.tenant_id, tx.rooftop_id, ro)
        for o in ops:
            self._insert_op(tx, tx.tenant_id, tx.rooftop_id, o)
        return self._bump_state(tx)

    def insert_repair_orders(self, tx: ScopedTransaction, ros: list[RepairOrder], ops: list[Operation]) -> int:
        """A batch of repair orders read from a dealer export, written in one transaction and one state bump."""
        for ro in ros:
            self._insert_ro(tx, tx.tenant_id, tx.rooftop_id, ro)
        for o in ops:
            self._insert_op(tx, tx.tenant_id, tx.rooftop_id, o)
        return self._bump_state(tx)

    def complete_operations(self, tx: ScopedTransaction, closes: list[tuple[str, int, int]]) -> int:
        """closes = [(op_id, start_min, end_min)] as recorded by the DMS when the technician closed each job."""
        for op_id, start, end in closes:
            tx.execute(
                "UPDATE operation SET state = 'COMPLETED', start_min = %s, end_min = %s, version = version + 1 WHERE tenant_id = %s AND rooftop_id = %s AND op_id = %s",
                (start, end, tx.tenant_id, tx.rooftop_id, op_id),
            )
        return self._bump_state(tx)

    # ----- Promise Network -----
    def upsert_group_membership(self, tx: ScopedTransaction, group_id: str, display_name: str, lat: float, lon: float, shares_capacity: bool = True) -> None:
        """A rooftop joins (or updates) its dealer group. Scoped: a store can only write its own membership."""
        tx.execute("DELETE FROM dealer_group_member WHERE tenant_id = %s AND rooftop_id = %s", (tx.tenant_id, tx.rooftop_id))
        tx.execute(
            "INSERT INTO dealer_group_member (tenant_id, rooftop_id, group_id, display_name, lat, lon, shares_capacity) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (tx.tenant_id, tx.rooftop_id, group_id, display_name, float(lat), float(lon), bool(shares_capacity)),
        )

    # ----- Promise Quote calibration -----
    def upsert_quote_calibration(self, tx: ScopedTransaction, mapping: dict[float, float], history_quotes: int, fitted_at: str) -> None:
        tx.execute("DELETE FROM quote_calibration WHERE tenant_id = %s AND rooftop_id = %s", (tx.tenant_id, tx.rooftop_id))
        tx.execute(
            "INSERT INTO quote_calibration (tenant_id, rooftop_id, mapping_json, history_quotes, fitted_at) VALUES (%s, %s, %s, %s, %s)",
            (tx.tenant_id, tx.rooftop_id, _dumps({str(k): float(v) for k, v in mapping.items()}), int(history_quotes), fitted_at),
        )

    # ----- planner job queue -----
    def insert_planner_job(self, tx: ScopedTransaction, job_id: str, kind: str, budget_s: float | None, requested_by: dict[str, Any], created_s: float) -> None:
        tx.execute(
            "INSERT INTO planner_job (job_id, tenant_id, rooftop_id, kind, budget_s, requested_by_json, status, attempts, created_s) VALUES (%s, %s, %s, %s, %s, %s, 'QUEUED', 0, %s)",
            (job_id, tx.tenant_id, tx.rooftop_id, kind, budget_s, _dumps(requested_by), created_s),
        )

    def finish_planner_job(self, tx: ScopedTransaction, job_id: str, status: str, result: dict[str, Any] | None, error: str | None, finished_s: float) -> None:
        tx.execute(
            "UPDATE planner_job SET status = %s, result_json = %s, error = %s, finished_s = %s WHERE tenant_id = %s AND rooftop_id = %s AND job_id = %s",
            (status, _dumps(result) if result is not None else None, error, finished_s, tx.tenant_id, tx.rooftop_id, job_id),
        )
