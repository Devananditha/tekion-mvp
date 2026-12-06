"""Application services behind the golden-path API: blast radius, recovery runs, value ledger."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any

from pravex.domain.models import Operation, OperationState, Principal, RooftopSnapshot
from pravex.domain.proposals import Proposal, VerificationReport
from pravex.kernel.commit import PromiseKernel
from pravex.planning.baselines import baseline_plans
from pravex.planning.economics import CostBreakdown, EconomicWeights, economic_cost
from pravex.planning.hybrid import HybridResult, PlanCandidate, default_budget_s, plan_hybrid

HYBRID_AGENT_ID = "agent-hybrid-planner"


# ------------------------------------------------------------------ blast radius
def blast_radius(snap: RooftopSnapshot) -> dict[str, Any]:
    """Which scheduled jobs the current state has broken, why, and which promises they put at risk."""
    techs = {t.tech_id: t for t in snap.technicians}
    bays = {b.bay_id: b for b in snap.bays}
    parts = {p.part_id: p for p in snap.parts}
    broken: dict[str, list[str]] = {}
    for op in snap.operations:
        if op.state != OperationState.PENDING or op.start_min is None or op.end_min is None:
            continue
        reasons: list[str] = []
        for r in op.required_parts:
            ready = r.eta_p90_min if r.eta_p90_min is not None else (parts[r.part_id].ready_at_min if r.part_id in parts else 10**6)
            if op.start_min < ready:
                reasons.append(f"part {r.part_id} ready at {ready} after planned start {op.start_min}")
        t = techs.get(op.tech_id or "")
        if t is None or op.start_min < t.available_from or op.end_min > t.available_to:
            reasons.append(f"technician {op.tech_id} unavailable")
        b = bays.get(op.bay_id or "")
        if b is None or not b.online:
            reasons.append(f"bay {op.bay_id} offline")
        if reasons:
            broken[op.op_id] = reasons
    # cascade along job dependencies
    changed = True
    while changed:
        changed = False
        for op in snap.operations:
            if op.op_id in broken or op.state != OperationState.PENDING:
                continue
            hit = [d for d in op.depends_on if d in broken]
            if hit:
                broken[op.op_id] = [f"waits for broken job {hit[0]}"]
                changed = True
    # started jobs whose bay failed or whose technician left: PRAVEX cannot move them, a manager decides
    interrupted: list[dict[str, Any]] = []
    for op in snap.operations:
        if op.state != OperationState.IN_PROGRESS:
            continue
        b = bays.get(op.bay_id or "")
        t = techs.get(op.tech_id or "")
        why = []
        if b is None or not b.online:
            why.append(f"bay {op.bay_id} offline under a started job")
        if t is None or t.available_to < snap.now_min:
            why.append(f"technician {op.tech_id} no longer on shift")
        if why:
            interrupted.append({"op_id": op.op_id, "ro_id": op.ro_id, "reasons": why})
    ro_of = {o.op_id: o.ro_id for o in snap.operations}
    ros = {r.ro_id: r for r in snap.repair_orders}
    at_risk = sorted({ro_of[o] for o in broken} | {str(j["ro_id"]) for j in interrupted})
    return {
        "state_version": snap.state_version,
        "now_min": snap.now_min,
        "broken_jobs": [{"op_id": k, "ro_id": ro_of[k], "reasons": v} for k, v in sorted(broken.items())],
        "interrupted_jobs": interrupted,
        "promises_at_risk": [{"ro_id": r, "promise_min": ros[r].promise_min, "priority": ros[r].priority} for r in at_risk],
        "summary": {
            "broken_jobs": len(broken),
            "interrupted_jobs": len(interrupted),
            "ros_at_risk": len(at_risk),
            "pending_jobs": sum(1 for o in snap.operations if o.state == OperationState.PENDING),
        },
    }


# ------------------------------------------------------------------ recovery
@dataclass
class RecoveryOutcome:
    run_id: str
    proposal: Proposal | None
    verification: VerificationReport | None
    hybrid: HybridResult
    baselines: dict[str, PlanCandidate]
    elapsed_ms: float
    extras: dict[str, Any] | None = None

    def evidence(self) -> dict[str, Any]:
        best = self.hybrid.best
        b2 = self.baselines.get("B2_advisor_rule")
        return {
            "run_id": self.run_id,
            "planner": best.method,
            "cpsat_status": self.hybrid.cpsat_status,
            "pravex_cost": best.cost.as_dict(),
            "baseline_costs": {k: v.cost.as_dict() for k, v in self.baselines.items()},
            "saving_vs_advisor_usd": round(b2.total_usd - best.total_usd, 2) if b2 else None,
            "saving_vs_wait_usd": round(self.baselines["B0_wait"].total_usd - best.total_usd, 2),
            "lower_bound_usd": self.hybrid.lower_bound_usd,
            "optimality_gap": self.hybrid.optimality_gap,
            "sourcing": {p: {"offer_id": o.offer_id, "eta_p90_min": o.eta_p90_min, "freight_usd": o.freight_usd} for p, o in best.sourcing.items()},
            "by_method_usd": self.hybrid.by_method,
            "timings_ms": {k: round(v, 1) for k, v in self.hybrid.timings_ms.items()},
            "elapsed_ms": round(self.elapsed_ms, 1),
            **(self.extras or {}),
        }


PROTECT_BUDGET_S = 6.0  # protection is proactive, not an emergency: it gets more search time than recovery


class NothingToProtect(Exception):
    """Protection found no plan that raises the expected number of promises kept."""


def run_recovery(
    kernel: PromiseKernel,
    snap: RooftopSnapshot,
    requested_by: Principal,
    *,
    weights: EconomicWeights,
    budget_s: float | None = None,
    source_event_ids: tuple[str, ...] = (),
    mode: str = "recover",
) -> RecoveryOutcome:
    """Plan, verify and store a proposal. ``mode="protect"`` is the early-recovery path: it re-plans a
    still-valid day so that promises Promise Confidence flags as at risk get slack before they break."""
    from pravex.agents.reference_agents import build_recovery_proposal
    from pravex.domain.models import Role
    from pravex.services.confidence import promise_confidence, robust_protect
    from pravex.services.ledger import basis_sha256, billing_basis

    t0 = time.perf_counter()
    run_id = str(uuid.uuid4())
    if budget_s is None:
        budget_s = default_budget_s(snap)  # already leaves room for baselines, confidence and the kernel
    moves: list[str] = []
    if mode == "protect":
        t_p = time.perf_counter()
        prot = robust_protect(snap, weights, budget_s=PROTECT_BUDGET_S)
        if prot is None:
            raise NothingToProtect("No safer plan found: the current plan already keeps as many promises as PRAVEX can protect.")
        moves = prot.moves
        freight = sum(float(getattr(o, "freight_usd", 0.0)) for o in prot.sourcing.values())
        best = PlanCandidate("robust_protect", prot.ops, prot.sourcing, economic_cost(snap, prot.ops, freight_usd=freight, weights=weights))
        hybrid = HybridResult(
            best=best,
            by_method={"robust_protect": best.total_usd},
            cpsat_status=f"LNS_{prot.evaluations}",
            timings_ms={"protect_ms": (time.perf_counter() - t_p) * 1000.0},
            evaluations=prot.evaluations,
        )
    else:
        hybrid = plan_hybrid(snap, weights=weights, budget_s=budget_s)
    baselines = baseline_plans(snap, weights, include_best_rule=False, cache=hybrid.rule_cache)
    # "before" is the plan the shop would otherwise run: the current plan when protecting a valid day,
    # the advisor's re-plan when recovering (a broken plan cannot be simulated honestly)
    before_label = "current plan" if mode == "protect" else "advisor rule re-plan"
    conf_before = promise_confidence(snap) if mode == "protect" else promise_confidence(snap, baselines["B2_advisor_rule"].ops)
    conf_after = promise_confidence(snap, hybrid.best.ops)
    current = PlanCandidate("current_plan", list(snap.operations), {}, economic_cost(snap, list(snap.operations), weights=weights))
    if mode == "protect":
        gain = conf_after["summary"]["expected_kept"] - conf_before["summary"]["expected_kept"]
        fewer_broken = current.cost.late_ro_count - hybrid.best.cost.late_ro_count
        if fewer_broken < 0 or (fewer_broken == 0 and gain < 0.3):
            raise NothingToProtect(f"No safer plan found (expected promises kept would change by {gain:+.1f}).")
        before_risk = {r["ro_id"] for r in conf_before["promises"] if r["band"] == "AT_RISK"}
        after = {r["ro_id"]: r for r in conf_after["promises"]}
        protected = fewer_broken + sum(1 for ro in before_risk if after.get(ro, {}).get("band") == "LIKELY")
        basis = billing_basis(
            run_id=run_id,
            mode="protect",
            counterfactual="current_plan",
            broken_counterfactual=current.cost.late_ro_count,
            broken_pravex=hybrid.best.cost.late_ro_count,
            spilled_min_counterfactual=current.cost.spilled_labour_min,
            spilled_min_pravex=hybrid.best.cost.spilled_labour_min,
            saving_usd=current.total_usd - hybrid.best.total_usd,
            expected_kept_before=conf_before["summary"]["expected_kept"],
            expected_kept_after=conf_after["summary"]["expected_kept"],
            protected_override=protected,
        )
    else:
        b2 = baselines["B2_advisor_rule"]
        basis = billing_basis(
            run_id=run_id,
            mode="recover",
            counterfactual="B2_advisor_rule",
            broken_counterfactual=b2.cost.late_ro_count,
            broken_pravex=hybrid.best.cost.late_ro_count,
            spilled_min_counterfactual=b2.cost.spilled_labour_min,
            spilled_min_pravex=hybrid.best.cost.spilled_labour_min,
            saving_usd=b2.total_usd - hybrid.best.total_usd,
            expected_kept_before=conf_before["summary"]["expected_kept"],
            expected_kept_after=conf_after["summary"]["expected_kept"],
        )
    proposal = build_recovery_proposal(
        snap,
        hybrid.best.ops,
        hybrid.best.sourcing,
        proposer_id=HYBRID_AGENT_ID,
        idempotency_key=f"{mode}-{run_id}",
        solver_status=hybrid.best.method[:32],
        source_event_ids=source_event_ids,
    )
    stored: Proposal | None = None
    report: VerificationReport | None = None
    if proposal is not None:
        # The planner agent proposes under its own identity; the requesting manager can then approve.
        agent = Principal(sub=HYBRID_AGENT_ID, role=Role.AGENT, tenant_id=requested_by.tenant_id, rooftop_id=requested_by.rooftop_id)
        stored, report = kernel.submit_proposal(proposal, agent)
    extras = _impact_extras(snap, hybrid.best, baselines)
    extras["mode"] = mode
    extras["billing_basis"] = basis
    extras["technician_pay"] = technician_pay_impact(snap, hybrid.best.ops)
    extras["confidence"] = {
        "before_label": before_label,
        "before": conf_before["summary"],
        "after": conf_after["summary"],
        "protect_moves": moves,
        "promises_after": conf_after["promises"][:40],
    }
    extras["variants"].append(_cheapest_variant(snap, weights))
    outcome = RecoveryOutcome(run_id, stored, report, hybrid, baselines, (time.perf_counter() - t0) * 1000.0, extras)
    kernel.record_recovery_run(
        requested_by, run_id, str(stored.proposal_id) if stored else None, snap.state_version, hybrid.best.method, outcome.evidence(), basis_sha256(basis)
    )
    return outcome


def _cheapest_variant(snap: RooftopSnapshot, weights: EconomicWeights) -> dict[str, Any]:
    """The trade-off the promise-first objective declines: the cheapest rule-based plan, ignoring promises."""
    from dataclasses import replace

    from pravex.services.dashboard import promise_outcomes

    w = replace(weights, promise_first=False)
    res = plan_hybrid(snap, weights=w, budget_s=0.3, use_cpsat=False, use_local_search=False)
    return {
        "variant_id": "CHEAPEST_IGNORING_PROMISES",
        "label": "Cheapest plan if promises did not come first",
        "cost": res.best.cost.as_dict(),
        **promise_outcomes(snap, res.best.ops),
    }


_VARIANTS = (
    ("B0_wait", "Hold and wait for the delayed part"),
    ("B2_advisor_rule", "Advisor rule: expedite only waiter promises"),
    ("B1_always_expedite", "Expedite every late part"),
)


def _impact_extras(snap: RooftopSnapshot, best: PlanCandidate, baselines: dict[str, PlanCandidate]) -> dict[str, Any]:
    """Business impact of the run in workshop terms, computed from the same plans the run compared."""
    from pravex.services.dashboard import completion_curve, promise_outcomes

    variants = []
    for key, label in _VARIANTS:
        if key in baselines:
            c = baselines[key]
            variants.append({"variant_id": key, "label": label, "cost": c.cost.as_dict(), **promise_outcomes(snap, c.ops)})
    variants.append(
        {"variant_id": "PRAVEX", "label": "PRAVEX joint plan: re-sequence + sourcing", "cost": best.cost.as_dict(), **promise_outcomes(snap, best.ops)}
    )
    b0, b2 = baselines["B0_wait"], baselines.get("B2_advisor_rule")
    fin_b0 = {r: v for r, v in _finish(b0.ops).items()}
    fin_best = _finish(best.ops)
    promised = {r.ro_id: r.promise_min for r in snap.repair_orders}
    ro_changes: list[dict[str, int | str]] = []
    for ro_id, f0 in fin_b0.items():
        f1 = fin_best.get(ro_id)
        if f1 is not None and f0 != f1:
            ro_changes.append({"ro_id": ro_id, "promise_min": promised[ro_id], "finish_no_action_min": f0, "finish_pravex_min": f1, "delta_min": f0 - f1})
    ro_changes.sort(key=lambda x: -abs(int(x["delta_min"])))
    po0, po1 = promise_outcomes(snap, b0.ops), promise_outcomes(snap, best.ops)
    return {
        "variants": variants,
        "impact": {
            "late_ros": {"no_action": po0["late_ros"], "pravex": po1["late_ros"]},
            "carried_ros": {"no_action": po0["carried_ros"], "pravex": po1["carried_ros"]},
            "late_minutes_today": {"no_action": po0["late_minutes"], "pravex": po1["late_minutes"]},
            "bay_hours_recovered": round(max(0, b0.cost.spilled_labour_min - best.cost.spilled_labour_min) / 60.0, 2),
            "cost_reduction_vs_advisor_pct": round(100.0 * (b2.total_usd - best.total_usd) / b2.total_usd, 1) if b2 and b2.total_usd > 0 else None,
            "cost_reduction_vs_wait_pct": round(100.0 * (b0.total_usd - best.total_usd) / b0.total_usd, 1) if b0.total_usd > 0 else None,
            "label": "modelled on synthetic data with configured rates; not booked revenue",
        },
        "curves": {
            "planned": completion_curve(snap, snap.operations),
            "after_disruption_no_action": completion_curve(snap, b0.ops),
            "recovered": completion_curve(snap, best.ops),
        },
        "ro_changes": ro_changes[:15],
    }


def _finish(ops: list[Operation]) -> dict[str, int]:
    out: dict[str, int] = {}
    for o in ops:
        if o.end_min is not None:
            out[o.ro_id] = max(out.get(o.ro_id, 0), o.end_min)
    return out


# ------------------------------------------------------------------ value ledger + business case
def value_summary(runs: list[dict[str, Any]], statuses: dict[str, str]) -> dict[str, Any]:
    """Realised (modelled) value counts only runs whose proposal was COMMITTED."""
    committed = [r for r in runs if r.get("proposal_id") and statuses.get(str(r["proposal_id"])) == "COMMITTED"]

    def _sum(key: str) -> float:
        return round(sum(float(r["payload"].get(key) or 0.0) for r in committed), 2)

    comp: dict[str, float] = {}
    for r in committed:
        base = r["payload"]["baseline_costs"]["B2_advisor_rule"]
        mine = r["payload"]["pravex_cost"]
        for k in ("lateness_usd", "spill_usd", "freight_usd", "overtime_usd", "churn_usd", "cash_usd"):
            comp[k] = round(comp.get(k, 0.0) + float(base[k]) - float(mine[k]), 2)
    return {
        "runs": len(runs),
        "committed_runs": len(committed),
        "saving_vs_advisor_usd": _sum("saving_vs_advisor_usd"),
        "saving_vs_wait_usd": _sum("saving_vs_wait_usd"),
        "saving_by_component_vs_advisor_usd": comp,
        "evidence_label": "MODELLED_ON_SYNTHETIC_STATE",
    }


def business_case(*, rooftops: int = 3000, ros_per_year: int = 16000, gross_per_bay_hour_usd: float = 110.0) -> dict[str, Any]:
    """The three-scenario table from the audit, computed, not typed."""
    rows = []
    for name, stall, hours in (("conservative", 0.02, 0.5), ("base", 0.05, 1.0), ("stretch", 0.08, 1.0)):
        per = ros_per_year * stall * hours * gross_per_bay_hour_usd
        rows.append(
            {
                "scenario": name,
                "stall_rate": stall,
                "bay_hours_recovered_per_event": hours,
                "value_per_rooftop_usd": round(per),
                "value_all_rooftops_usd": round(per * rooftops),
            }
        )
    return {
        "rooftops": rooftops,
        "ros_per_rooftop_year": ros_per_year,
        "gross_per_bay_hour_usd": gross_per_bay_hour_usd,
        "scenarios": rows,
        "label": "PLANNING_ASSUMPTIONS_NOT_OBSERVED",
    }


def cost_dict(c: CostBreakdown) -> dict[str, float | int]:
    return c.as_dict()


FLAT_RATE_LOSS_FLAG_H = 1.0  # a re-plan that takes more than this many flagged hours from one technician is flagged


def technician_pay_impact(snap: RooftopSnapshot, new_ops: list[Operation]) -> dict[str, Any]:
    """Most US technicians are paid flat rate, i.e. by the hours of work they complete. A re-plan that
    moves jobs between technicians moves pay. Reported per technician (hours of work scheduled to finish today,
    before and after), with anyone who loses more than ``FLAT_RATE_LOSS_FLAG_H`` flagged for the manager."""
    close = snap.calendar.overtime_close_min if snap.calendar.overtime_approved else snap.calendar.close_min

    def hours(ops: Any) -> dict[str, float]:
        out: dict[str, float] = {}
        for o in ops:
            if o.tech_id and o.end_min is not None and o.end_min <= close and o.state != OperationState.CANCELLED:
                out[o.tech_id] = out.get(o.tech_id, 0.0) + o.duration_min / 60.0
        return out

    before, after = hours(snap.operations), hours(new_ops)
    deltas: dict[str, tuple[float, float]] = {}
    for t in sorted(set(before) | set(after)):
        b, a = round(before.get(t, 0.0), 2), round(after.get(t, 0.0), 2)
        if abs(a - b) >= 0.01:
            deltas[t] = (b, a)
    rows = [{"tech_id": t, "hours_before": b, "hours_after": a, "delta_h": round(a - b, 2)} for t, (b, a) in deltas.items()]
    flagged = [r for t, r in zip(deltas, rows, strict=True) if deltas[t][1] - deltas[t][0] <= -FLAT_RATE_LOSS_FLAG_H]
    return {
        "changed": rows,
        "flagged": flagged,
        "max_loss_h": round(-min([0.0] + [a - b for b, a in deltas.values()]), 2),
        "note": "flat-rate pay follows completed hours; flagged technicians lose more than 1 hour of work today",
    }


def recovery_payload(out: RecoveryOutcome) -> dict[str, Any]:
    """The API's answer for a recovery run, shared by the synchronous route and the planner workers."""
    prop = out.proposal
    return {
        "run_id": out.run_id,
        "proposal": None
        if prop is None
        else {
            "proposal_id": str(prop.proposal_id),
            "proposal_hash": prop.proposal_hash(),
            "status": prop.status.value,
            "proposer_id": prop.proposer_id,
            "actions": [a.model_dump(mode="json") for a in prop.actions],
            "action_counts": {t: sum(1 for a in prop.actions if a.action_type.value == t) for t in sorted({a.action_type.value for a in prop.actions})},
        },
        "verification": None if out.verification is None else out.verification.model_dump(mode="json"),
        "evidence": out.evidence(),
    }
