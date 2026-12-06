"""What-if sandbox: perturb an in-memory copy of the snapshot and compare plans. Nothing is persisted."""

from __future__ import annotations

from typing import Any

from pravex.domain.errors import EntityNotFoundError
from pravex.domain.models import OperationState, RooftopSnapshot
from pravex.planning.baselines import baseline_plans
from pravex.planning.economics import EconomicWeights
from pravex.planning.hybrid import plan_hybrid
from pravex.services.dashboard import promise_outcomes
from pravex.services.recovery import blast_radius


def perturb(snap: RooftopSnapshot, kind: str, target_id: str, delay_min: int) -> RooftopSnapshot:
    now = snap.now_min
    if kind in ("PARTS_DELAY", "PART_ARRIVES"):
        part = next((p for p in snap.parts if p.part_id == target_id), None)
        if part is None:
            raise EntityNotFoundError(f"Part {target_id} not found in scope.")
        new_ready = max(part.ready_at_min, now) + delay_min if kind == "PARTS_DELAY" else max(now, now + delay_min)
        parts = tuple(p.model_copy(update={"ready_at_min": new_ready}) if p.part_id == target_id else p for p in snap.parts)
        ops = tuple(
            o.model_copy(
                update={
                    "required_parts": tuple(
                        r.model_copy(update={"eta_p50_min": max(now, new_ready - 20), "eta_p90_min": new_ready}) if r.part_id == target_id else r
                        for r in o.required_parts
                    )
                }
            )
            for o in snap.operations
        )
        return snap.model_copy(update={"parts": parts, "operations": ops})
    if kind == "TECH_ABSENCE":
        if not any(t.tech_id == target_id for t in snap.technicians):
            raise EntityNotFoundError(f"Technician {target_id} not found in scope.")
        busy = {o.tech_id for o in snap.operations if o.state == OperationState.IN_PROGRESS}
        if target_id in busy:
            raise ValueError("technician is mid-job; absence would strand in-progress work")
        techs = tuple(
            t.model_copy(update={"available_to": max(t.available_from + 1, now + delay_min)}) if t.tech_id == target_id else t for t in snap.technicians
        )
        return snap.model_copy(update={"technicians": techs})
    if not any(b.bay_id == target_id for b in snap.bays):
        raise EntityNotFoundError(f"Bay {target_id} not found in scope.")
    if any(o.bay_id == target_id and o.state == OperationState.IN_PROGRESS for o in snap.operations):
        raise ValueError("bay has a job in progress")
    return snap.model_copy(update={"bays": tuple(b.model_copy(update={"online": False}) if b.bay_id == target_id else b for b in snap.bays)})


def run_whatif(snap: RooftopSnapshot, kind: str, target_id: str, delay_min: int, *, weights: EconomicWeights, budget_s: float) -> dict[str, Any]:
    try:
        alt = perturb(snap, kind, target_id, delay_min)
    except ValueError as exc:
        return {"sandbox": True, "accepted": False, "reason": str(exc)}
    base_b = baseline_plans(snap, weights, include_best_rule=False)
    alt_b = baseline_plans(alt, weights, include_best_rule=False)
    alt_h = plan_hybrid(alt, weights=weights, budget_s=budget_s)
    br = blast_radius(alt)
    return {
        "sandbox": True,
        "accepted": True,
        "scenario": {"kind": kind, "target_id": target_id, "delay_min": delay_min},
        "blast_radius": br["summary"],
        "promises_at_risk": br["promises_at_risk"][:12],
        "current_no_action": {"cost_usd": base_b["B0_wait"].total_usd, **promise_outcomes(snap, base_b["B0_wait"].ops)},
        "scenario_no_action": {"cost_usd": alt_b["B0_wait"].total_usd, **promise_outcomes(alt, alt_b["B0_wait"].ops)},
        "scenario_advisor_rule": {"cost_usd": alt_b["B2_advisor_rule"].total_usd, **promise_outcomes(alt, alt_b["B2_advisor_rule"].ops)},
        "scenario_pravex": {"cost_usd": alt_h.best.total_usd, "planner": alt_h.best.method, **promise_outcomes(alt, alt_h.best.ops)},
        "note": "sandbox only: no proposal, no state change, no write-back",
    }
