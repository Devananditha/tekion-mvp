from __future__ import annotations

from copy import deepcopy
import time

from app.planning.contracts import CandidatePlan, PlannerOptions, PlannerStrategy, PlanningSnapshot
from app.services.recovery import create_recovery


class BaselinePlanner:
    """Adapter wrapping the canonical V1 recovery engine without changing its semantics."""

    planner_id = "v1-baseline-cpsat"
    planner_version = "1.0.0"

    def plan(
        self,
        snapshot: PlanningSnapshot,
        options: PlannerOptions,
        *,
        recovery_fn=None,
    ) -> CandidatePlan:
        t0 = time.perf_counter()
        state = deepcopy(snapshot.raw_state)
        baseline_state = deepcopy(snapshot.baseline_state) if snapshot.baseline_state else None
        fn = recovery_fn or create_recovery
        recovery = fn(
            state,
            baseline_state=baseline_state,
            stage_time_limit_sec=float(options.time_limit_sec),
            total_time_limit_sec=float(options.total_time_limit_sec),
        )
        runtime_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        status = str(recovery.get("status", "INFEASIBLE"))
        feasible = status == "FEASIBLE"
        actions = list(recovery.get("actions") or [])
        assigned_ros = {a.get("repair_order_id") for a in actions}
        unassigned = [
            ro["id"]
            for ro in snapshot.repair_orders
            if ro.get("id") not in assigned_ros
        ]
        ledger = recovery.get("ledger") or {}
        return CandidatePlan(
            planner_id=self.planner_id,
            planner_version=self.planner_version,
            strategy=PlannerStrategy.BASELINE,
            status=status,
            feasible=feasible,
            assignments=actions,
            unassigned_jobs=unassigned,
            selected_supplier=recovery.get("selected_supplier"),
            accepted_offers=list(recovery.get("accepted_offers") or []),
            pareto_frontier=list(recovery.get("pareto_frontier") or []),
            rejected_offers=list(recovery.get("rejected_offers") or []),
            objective_components=ledger.get("objective_components") or [],
            ledger=ledger or None,
            parameters={
                "time_limit_sec": options.time_limit_sec,
                "total_time_limit_sec": options.total_time_limit_sec,
                "seed": options.seed,
            },
            seed=options.seed,
            runtime_ms=float(recovery.get("solver_runtime_ms") or runtime_ms),
            solver_status=str(recovery.get("solver_status") or "UNKNOWN"),
            termination_reason=str(recovery.get("termination_reason") or "UNKNOWN"),
            fallback_reason=recovery.get("fallback_reason"),
            no_recovery_reason=recovery.get("no_recovery_reason"),
            reason=recovery.get("reason"),
            diagnostics={
                "engine": recovery.get("engine"),
                "outcome": recovery.get("outcome"),
            },
            input_snapshot_hash=snapshot.snapshot_hash,
            raw_recovery=recovery,
        )
