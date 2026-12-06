"""Fail-closed C1-C7 constraint verifier independent of any solver or planner."""

from __future__ import annotations

import time
from collections import defaultdict

from pravex.domain.models import (
    Bay,
    Operation,
    OperationState,
    PartInventory,
    RepairOrder,
    RooftopSnapshot,
    SupplierOffer,
    Technician,
    VehiclePhysicalState,
)
from pravex.domain.proposals import ActionType, Proposal, VerificationReport, Violation
from pravex.verify.sweepline import find_overlaps

VERIFIER_VERSION = "1.0.0"


class IndependentVerifier:
    def verify(self, proposal: Proposal, snapshot: RooftopSnapshot, *, max_violations: int = 100) -> VerificationReport:
        t0 = time.perf_counter()
        violations: list[Violation] = []

        bays: dict[str, Bay] = {b.bay_id: b for b in snapshot.bays}
        techs: dict[str, Technician] = {t.tech_id: t for t in snapshot.technicians}
        parts: dict[str, PartInventory] = {p.part_id: p for p in snapshot.parts}
        ros: dict[str, RepairOrder] = {r.ro_id: r for r in snapshot.repair_orders}
        ops: dict[str, Operation] = {o.op_id: o for o in snapshot.operations}
        offers: dict[str, SupplierOffer] = {f.offer_id: f for f in snapshot.supplier_offers}

        candidate_ops: dict[str, Operation] = dict(ops)
        part_eta_override: dict[str, int] = {}
        extra_part_holds: dict[str, int] = defaultdict(int)
        authorised_moves: set[str] = set()

        for action in proposal.actions:
            if action.action_type == ActionType.AUTHORISE_VEHICLE_MOVE and action.ro_id:
                authorised_moves.add(action.ro_id)
            elif action.action_type == ActionType.HOLD_PART:
                if not action.part_id or action.part_id not in parts:
                    violations.append(
                        Violation(
                            constraint_id="C2",
                            entity_ids=(action.part_id or "UNKNOWN_PART",),
                            message="Cannot hold unknown part ID.",
                            evidence={"part_id": action.part_id},
                        )
                    )
                else:
                    extra_part_holds[action.part_id] += action.qty or 1
            elif action.action_type == ActionType.SELECT_SUPPLIER_OFFER:
                if not action.offer_id or action.offer_id not in offers:
                    violations.append(
                        Violation(
                            constraint_id="C2",
                            entity_ids=(action.offer_id or "UNKNOWN_OFFER",),
                            message="Supplier offer does not exist in snapshot.",
                            evidence={"offer_id": action.offer_id},
                        )
                    )
                else:
                    offer = offers[action.offer_id]
                    if not (offer.fitment_verified and offer.quote_fresh and offer.geo_reachable and offer.receiving_feasible):
                        violations.append(
                            Violation(
                                constraint_id="C2",
                                entity_ids=(offer.offer_id, offer.part_id),
                                message="Supplier offer failed eligibility gates.",
                                evidence={"offer_id": offer.offer_id},
                            )
                        )
                    elif action.part_id is not None and action.part_id != offer.part_id:
                        violations.append(
                            Violation(
                                constraint_id="C2",
                                entity_ids=(offer.offer_id, action.part_id),
                                message="Declared part does not match the supplier offer.",
                                evidence={"offer_part": offer.part_id},
                            )
                        )
                    elif offer.qty_available < (action.qty or 1):
                        violations.append(
                            Violation(
                                constraint_id="C2",
                                entity_ids=(offer.offer_id, offer.part_id),
                                message="Supplier offer quantity insufficient.",
                                evidence={"available": offer.qty_available},
                            )
                        )
                    else:
                        part_eta_override[offer.part_id] = min(part_eta_override.get(offer.part_id, offer.eta_p90_min), offer.eta_p90_min)
            elif action.action_type == ActionType.DEFER_OPERATION:
                if not action.op_id or action.op_id not in ops:
                    violations.append(
                        Violation(
                            constraint_id="C3",
                            entity_ids=(action.op_id or "UNKNOWN_OP",),
                            message="Attempted to defer unknown operation.",
                            evidence={"op_id": action.op_id},
                        )
                    )
                    continue
                orig = ops[action.op_id]
                if orig.state in (OperationState.COMPLETED, OperationState.IN_PROGRESS):
                    violations.append(
                        Violation(
                            constraint_id="C5",
                            entity_ids=(orig.op_id,),
                            message="Started or completed operation cannot be deferred.",
                            evidence={"state": orig.state.value},
                        )
                    )
                    continue
                candidate_ops[orig.op_id] = orig.model_copy(update={"start_min": None, "end_min": None, "bay_id": None, "tech_id": None})
            elif action.action_type == ActionType.RESCHEDULE_OPERATION:
                if not action.op_id or action.op_id not in ops:
                    violations.append(
                        Violation(
                            constraint_id="C3",
                            entity_ids=(action.op_id or "UNKNOWN_OP",),
                            message="Attempted to reschedule unknown operation.",
                            evidence={"op_id": action.op_id},
                        )
                    )
                    continue
                orig = ops[action.op_id]
                if orig.state in (OperationState.COMPLETED, OperationState.IN_PROGRESS):
                    violations.append(
                        Violation(
                            constraint_id="C5",
                            entity_ids=(orig.op_id,),
                            message="Started or completed operation is immutable.",
                            evidence={"state": orig.state.value},
                        )
                    )
                    continue
                new_start = action.start_min if action.start_min is not None else orig.start_min
                new_end = action.end_min if action.end_min is not None else (new_start + orig.duration_min if new_start is not None else orig.end_min)
                candidate_ops[orig.op_id] = orig.model_copy(
                    update={"start_min": new_start, "end_min": new_end, "bay_id": action.bay_id or orig.bay_id, "tech_id": action.tech_id or orig.tech_id}
                )

        part_demand: dict[str, int] = defaultdict(int, extra_part_holds)
        for op in candidate_ops.values():
            if op.state not in (OperationState.COMPLETED, OperationState.CANCELLED):
                for req in op.required_parts:
                    part_demand[req.part_id] += req.qty

        for part_id, total_needed in part_demand.items():
            inv = parts.get(part_id)
            if inv is None:
                violations.append(
                    Violation(constraint_id="C2", entity_ids=(part_id,), message="Required part missing from inventory.", evidence={"needed": total_needed})
                )
                continue
            if not inv.fitment_verified or not inv.quote_fresh:
                violations.append(
                    Violation(
                        constraint_id="C2",
                        entity_ids=(part_id,),
                        message="Part fails fitment or freshness gate (fail-closed).",
                        evidence={"fitment_verified": inv.fitment_verified, "quote_fresh": inv.quote_fresh},
                    )
                )
            available = max(0, inv.qty_on_hand - inv.qty_reserved)
            if part_id not in part_eta_override and total_needed > available:
                violations.append(
                    Violation(
                        constraint_id="C2",
                        entity_ids=(part_id,),
                        message="Shared part stock over-allocated.",
                        evidence={"needed": total_needed, "available": available},
                    )
                )

        bay_intervals: dict[str, list[tuple[int, int, str]]] = defaultdict(list)
        tech_intervals: dict[str, list[tuple[int, int, str]]] = defaultdict(list)
        cal = snapshot.calendar
        max_close = cal.overtime_close_min if cal.overtime_approved else cal.close_min

        for op in candidate_ops.values():
            if op.state == OperationState.CANCELLED or op.start_min is None or op.end_min is None:
                continue
            if op.state == OperationState.COMPLETED or (op.state == OperationState.IN_PROGRESS and op == ops.get(op.op_id)):
                # History is not re-litigated: completed work, and started work the proposal does not touch,
                # are facts reported by the DMS. They only occupy their resources. (A lift that fails under a
                # car mid-job must not make every recovery unverifiable; the blast radius flags that job.)
                if op.tech_id:
                    tech_intervals[op.tech_id].append((op.start_min, op.end_min, op.op_id))
                if op.bay_id:
                    bay_intervals[op.bay_id].append((op.start_min, op.end_min, op.op_id))
                continue
            if op.end_min - op.start_min != op.duration_min:
                violations.append(
                    Violation(
                        constraint_id="C5",
                        entity_ids=(op.op_id,),
                        message="Scheduled duration mismatch.",
                        evidence={"start": op.start_min, "end": op.end_min, "duration": op.duration_min},
                    )
                )

            tech = techs.get(op.tech_id or "")
            if tech is None:
                violations.append(
                    Violation(constraint_id="C1", entity_ids=(op.op_id, op.tech_id or "NONE"), message="Unknown technician.", evidence={"tech_id": op.tech_id})
                )
            else:
                if op.required_skill not in tech.skills:
                    violations.append(
                        Violation(
                            constraint_id="C1",
                            entity_ids=(op.op_id, tech.tech_id),
                            message="Technician lacks required skill.",
                            evidence={"required_skill": op.required_skill},
                        )
                    )
                if op.required_cert and op.required_cert not in tech.certifications:
                    violations.append(
                        Violation(
                            constraint_id="C1",
                            entity_ids=(op.op_id, tech.tech_id),
                            message="Technician lacks required certification.",
                            evidence={"required_cert": op.required_cert},
                        )
                    )
                if op.end_min > tech.cert_valid_until_min:
                    violations.append(
                        Violation(
                            constraint_id="C1",
                            entity_ids=(op.op_id, tech.tech_id),
                            message="Certification expires before operation ends.",
                            evidence={"op_end": op.end_min, "cert_valid_until": tech.cert_valid_until_min},
                        )
                    )
                if op.start_min < tech.available_from or op.end_min > tech.available_to:
                    violations.append(
                        Violation(
                            constraint_id="C5",
                            entity_ids=(op.op_id, tech.tech_id),
                            message="Outside technician shift.",
                            evidence={"window": [op.start_min, op.end_min]},
                        )
                    )
                tech_intervals[tech.tech_id].append((op.start_min, op.end_min, op.op_id))

            for req in op.required_parts:
                if not req.fitment_verified or not req.quote_fresh:
                    violations.append(
                        Violation(
                            constraint_id="C2",
                            entity_ids=(op.op_id, req.part_id),
                            message="Part requirement unverified or stale.",
                            evidence={"part_id": req.part_id},
                        )
                    )
                inv = parts.get(req.part_id)
                ready_at = part_eta_override.get(req.part_id, req.eta_p90_min if req.eta_p90_min is not None else (inv.ready_at_min if inv else 100_000))
                if op.start_min < ready_at:
                    violations.append(
                        Violation(
                            constraint_id="C2",
                            entity_ids=(op.op_id, req.part_id),
                            message="Starts before P90 part arrival.",
                            evidence={"start_min": op.start_min, "part_ready_p90": ready_at},
                        )
                    )

            for dep_id in op.depends_on:
                dep = candidate_ops.get(dep_id)
                if dep is None or dep.end_min is None:
                    violations.append(
                        Violation(
                            constraint_id="C3", entity_ids=(op.op_id, dep_id), message="Dependency missing or unscheduled.", evidence={"depends_on": dep_id}
                        )
                    )
                elif dep.end_min > op.start_min:
                    violations.append(
                        Violation(
                            constraint_id="C3",
                            entity_ids=(op.op_id, dep_id),
                            message="Starts before predecessor ends.",
                            evidence={"dep_end": dep.end_min, "op_start": op.start_min},
                        )
                    )

            bay = bays.get(op.bay_id or "")
            if bay is None or not bay.online:
                violations.append(
                    Violation(constraint_id="C4", entity_ids=(op.op_id, op.bay_id or "NONE"), message="Bay unknown or offline.", evidence={"bay_id": op.bay_id})
                )
            else:
                if op.required_bay_capability not in bay.capabilities:
                    violations.append(
                        Violation(
                            constraint_id="C4",
                            entity_ids=(op.op_id, bay.bay_id),
                            message="Bay lacks required capability.",
                            evidence={"required": op.required_bay_capability},
                        )
                    )
                if op.vehicle_weight_kg > bay.max_lift_kg:
                    violations.append(
                        Violation(
                            constraint_id="C4",
                            entity_ids=(op.op_id, bay.bay_id),
                            message="Vehicle exceeds bay lift rating.",
                            evidence={"weight_kg": op.vehicle_weight_kg, "max_lift_kg": bay.max_lift_kg},
                        )
                    )
                bay_intervals[bay.bay_id].append((op.start_min, op.end_min, op.op_id))

            if op.start_min < cal.open_min or op.end_min > max_close:
                violations.append(
                    Violation(
                        constraint_id="C5", entity_ids=(op.op_id,), message="Outside operating calendar.", evidence={"window": [op.start_min, op.end_min]}
                    )
                )

            ro = ros.get(op.ro_id)
            if ro is not None:
                if ro.vehicle_state == VehiclePhysicalState.UNKNOWN:
                    violations.append(
                        Violation(
                            constraint_id="C7",
                            entity_ids=(op.op_id, ro.ro_id),
                            message="Vehicle physical state is UNKNOWN (fail-closed).",
                            evidence={"state": "UNKNOWN"},
                        )
                    )
                elif (
                    ro.vehicle_state == VehiclePhysicalState.IMMOBILISED
                    and ro.immobilised_bay_id
                    and op.bay_id != ro.immobilised_bay_id
                    and ro.ro_id not in authorised_moves
                ):
                    violations.append(
                        Violation(
                            constraint_id="C7",
                            entity_ids=(op.op_id, ro.ro_id, op.bay_id or "NONE"),
                            message="Immobilised vehicle moved without authorisation.",
                            evidence={"immobilised_bay": ro.immobilised_bay_id},
                        )
                    )

        for tech_id, intervals in tech_intervals.items():
            for op_a, op_b, ts in find_overlaps(intervals, max_overlaps=max(1, max_violations - len(violations))):
                violations.append(
                    Violation(
                        constraint_id="C6", entity_ids=(tech_id, op_a, op_b), message="Technician double-booked.", evidence={"tech_id": tech_id, "at_min": ts}
                    )
                )

        for bay_id, intervals in bay_intervals.items():
            for op_a, op_b, ts in find_overlaps(intervals, max_overlaps=max(1, max_violations - len(violations))):
                violations.append(
                    Violation(constraint_id="C7", entity_ids=(bay_id, op_a, op_b), message="Bay double-booked.", evidence={"bay_id": bay_id, "at_min": ts})
                )

        duration_ms = (time.perf_counter() - t0) * 1000.0
        return VerificationReport(
            ok=len(violations) == 0,
            violations=tuple(violations),
            checked_snapshot_hash=snapshot.snapshot_hash(),
            verifier_version=VERIFIER_VERSION,
            duration_ms=round(duration_ms, 3),
        )
