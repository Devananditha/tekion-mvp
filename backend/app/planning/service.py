from __future__ import annotations

from copy import deepcopy
from typing import Any

from app.domain.scenario import snapshot_hash as compute_snapshot_hash
from app.planning.baseline_planner import BaselinePlanner
from app.planning.contracts import (
    CandidatePlan,
    EvaluationResult,
    PlannerOptions,
    PlannerStrategy,
    PlanningSnapshot,
    ShadowComparison,
    ValidationResult,
    stable_digest,
)
from app.planning.v4_planner import V4Planner
from app.services.arena import build_read_set
from app.services.verifier import verify_actions


class RecoveryApplicationService:
    """Single orchestration boundary: Snapshot -> PlannerPort -> Independent Verifier -> V1 Kernel."""

    def __init__(self) -> None:
        self._baseline = BaselinePlanner()
        self._v4 = V4Planner()

    def build_snapshot(
        self,
        *,
        tenant_id: str,
        rooftop_id: str,
        state: dict[str, Any],
        baseline_state: dict[str, Any] | None = None,
    ) -> PlanningSnapshot:
        state_copy = deepcopy(state)
        base_copy = deepcopy(baseline_state) if baseline_state else deepcopy(state)
        sh = state_copy.get("snapshot_hash") or compute_snapshot_hash(state_copy)
        read_set = build_read_set(state_copy)
        frozen = [
            {
                "repair_order_id": ro["id"],
                "bay_id": ro.get("bay_id"),
                "technician_id": ro.get("technician_id"),
                "start_min": ro.get("start_min"),
                "end_min": ro.get("end_min"),
                "physical_state": ro.get("physical_state"),
            }
            for ro in state_copy.get("repair_orders", [])
            if ro.get("physical_state") in {"BLOCKED", "MOVEMENT_REQUIRED"}
        ]
        return PlanningSnapshot(
            tenant_id=tenant_id,
            rooftop_id=rooftop_id,
            scenario_id=str(state_copy.get("scenario_id", "S-MATH-01")),
            schedule_version=int(state_copy.get("state_version", 1)),
            snapshot_hash=sh,
            read_set=read_set,
            repair_orders=state_copy.get("repair_orders", []),
            operations=state_copy.get("operations", []),
            technicians=state_copy.get("technicians", []),
            bays=state_copy.get("bays", []),
            parts=state_copy.get("parts", {}),
            supplier_offers=state_copy.get("supplier_offers", []),
            operating_calendar=state_copy.get("operating_calendar", {}),
            disruptions=state_copy.get("disruptions", []),
            frozen_assignments=frozen,
            metadata={"currency": state_copy.get("currency", "USD")},
            raw_state=state_copy,
            baseline_state=base_copy,
        )

    def verify_candidate(self, snapshot: PlanningSnapshot, candidate: CandidatePlan, proposal_id: str = "eval-preview") -> ValidationResult:
        if not candidate.feasible or not candidate.assignments:
            return ValidationResult(
                valid=False,
                violations=[{"constraint": "FEASIBILITY", "reason": candidate.no_recovery_reason or candidate.reason or "INFEASIBLE"}],
                checked_constraints=[],
                verifier_version="verifier-c1-c7-v1",
                validation_hash=stable_digest({"valid": False, "snapshot": snapshot.snapshot_hash, "reason": candidate.no_recovery_reason}),
                input_snapshot_hash=snapshot.snapshot_hash,
            )
        supplier_id = candidate.selected_supplier.get("supplier_id") if candidate.selected_supplier else None
        ver = verify_actions(proposal_id, candidate.assignments, snapshot.raw_state, supplier_id=supplier_id)
        violations: list[dict[str, Any]] = []
        checked: list[dict[str, Any]] = []
        for c in ver.constraints:
            checked.append({"id": c.constraint_id, "name": c.name, "passed": c.passed, "details": c.violations})
            if not c.passed:
                for d in c.violations:
                    violations.append({"constraint": c.constraint_id, "name": c.name, "detail": d})
        is_valid = ver.verdict == "PASS"
        vhash = stable_digest(
            {
                "valid": is_valid,
                "snapshot": snapshot.snapshot_hash,
                "constraints": checked,
                "assignments": candidate.assignments,
            }
        )
        return ValidationResult(
            valid=is_valid,
            violations=violations,
            checked_constraints=checked,
            verifier_version=ver.verifier_version,
            validation_hash=vhash,
            input_snapshot_hash=snapshot.snapshot_hash,
        )

    def _decision_factors(self, snapshot: PlanningSnapshot, candidate: CandidatePlan, validation: ValidationResult) -> dict[str, Any]:
        baseline_by_op = {
            ro["id"]: ro for ro in snapshot.repair_orders
        }
        moved = 0
        for a in candidate.assignments:
            ro = baseline_by_op.get(a.get("repair_order_id"))
            if ro and (a.get("start_min") != ro.get("start_min") or a.get("bay_id") != ro.get("bay_id") or a.get("technician_id") != ro.get("technician_id")):
                moved += 1
        ledger = candidate.ledger or {}
        return {
            "planner_id": candidate.planner_id,
            "planner_version": candidate.planner_version,
            "strategy": candidate.strategy.value,
            "feasible": candidate.feasible,
            "verifier_valid": validation.valid,
            "jobs_moved": moved,
            "unassigned_count": len(candidate.unassigned_jobs),
            "selected_supplier": candidate.selected_supplier.get("supplier_id") if candidate.selected_supplier else None,
            "on_time_promise_pct_after": ledger.get("on_time_promise_pct_after"),
            "weighted_lateness_min": ledger.get("weighted_lateness_min_after"),
            "runtime_ms": candidate.runtime_ms,
            "solver_status": candidate.solver_status,
            "fallback_reason": candidate.fallback_reason,
            "binding_constraints": [v["constraint"] for v in validation.violations[:5]],
        }

    def evaluate(
        self,
        snapshot: PlanningSnapshot,
        options: PlannerOptions | None = None,
        *,
        baseline_fn=None,
    ) -> EvaluationResult:
        opts = options or PlannerOptions()
        if opts.strategy == PlannerStrategy.BASELINE:
            candidate = self._baseline.plan(snapshot, opts, recovery_fn=baseline_fn)
            validation = self.verify_candidate(snapshot, candidate)
        else:
            candidate = self._v4.plan(snapshot, opts)
            validation = self.verify_candidate(snapshot, candidate)
            if (not candidate.feasible or not validation.valid) and opts.allow_fallback:
                fb_reason = candidate.fallback_reason or (
                    "VERIFIER_REJECTED_V4" if candidate.feasible and not validation.valid else candidate.no_recovery_reason or "V4_INFEASIBLE"
                )
                fallback_candidate = self._baseline.plan(
                    snapshot,
                    opts.model_copy(update={"strategy": PlannerStrategy.BASELINE}),
                    recovery_fn=baseline_fn,
                )
                fallback_validation = self.verify_candidate(snapshot, fallback_candidate)
                fallback_candidate.fallback_reason = fb_reason
                fallback_candidate.diagnostics = {
                    **fallback_candidate.diagnostics,
                    "fallback_from": opts.strategy.value,
                    "v4_runtime_ms": candidate.runtime_ms,
                    "v4_violations": validation.violations,
                }
                candidate = fallback_candidate
                validation = fallback_validation

        factors = self._decision_factors(snapshot, candidate, validation)
        return EvaluationResult(
            snapshot_hash=snapshot.snapshot_hash,
            schedule_version=snapshot.schedule_version,
            scenario_id=snapshot.scenario_id,
            candidate=candidate,
            validation=validation,
            decision_factors=factors,
        )

    def compare_shadow(self, snapshot: PlanningSnapshot, options: PlannerOptions | None = None) -> ShadowComparison:
        opts = options or PlannerOptions(strategy=PlannerStrategy.V4_ENSEMBLE, allow_fallback=False)
        base_eval = self.evaluate(snapshot, PlannerOptions(strategy=PlannerStrategy.BASELINE, time_limit_sec=opts.time_limit_sec, total_time_limit_sec=opts.total_time_limit_sec, seed=opts.seed))
        v4_opts = opts.model_copy(update={"strategy": PlannerStrategy.V4_ENSEMBLE if opts.strategy == PlannerStrategy.BASELINE else opts.strategy, "allow_fallback": False})
        v4_eval = self.evaluate(snapshot, v4_opts)

        b_led = base_eval.candidate.ledger or {}
        v_led = v4_eval.candidate.ledger or {}
        comparison = {
            "baseline_feasible": base_eval.candidate.feasible and base_eval.validation.valid,
            "v4_feasible": v4_eval.candidate.feasible and v4_eval.validation.valid,
            "baseline_runtime_ms": base_eval.candidate.runtime_ms,
            "v4_runtime_ms": v4_eval.candidate.runtime_ms,
            "baseline_on_time_pct": b_led.get("on_time_promise_pct_after"),
            "v4_on_time_pct": v_led.get("on_time_promise_pct_after"),
            "baseline_weighted_late_min": b_led.get("weighted_lateness_min_after"),
            "v4_weighted_late_min": v_led.get("weighted_lateness_min_after"),
        }
        return ShadowComparison(
            snapshot_hash=snapshot.snapshot_hash,
            schedule_version=snapshot.schedule_version,
            scenario_id=snapshot.scenario_id,
            baseline=base_eval,
            v4=v4_eval,
            comparison=comparison,
        )
