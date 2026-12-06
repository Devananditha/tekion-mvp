"""Fail-closed candidate portfolio selection."""

from __future__ import annotations

from dataclasses import dataclass

from pravex.domain.models import Operation
from pravex.planning.objective import ObjectiveTuple

PLANNER_PRIORITY = {"cpsat_integrated": 0, "selective_repair": 1, "heuristic_slack": 2, "edd": 3, "fifo": 4}
ACCEPTED_STATUSES = {"OPTIMAL", "FEASIBLE", "HEURISTIC_FEASIBLE", "SELECTIVE_REPAIR_HOP_1", "SELECTIVE_REPAIR_HOP_2"}


@dataclass(frozen=True)
class PlannerCandidate:
    planner_name: str
    feasible: bool
    verified: bool
    solver_status: str
    objective: ObjectiveTuple | None
    runtime_ms: float
    scheduled_ops: tuple[Operation, ...]
    selected_offer_id: str | None = None


def select_best_candidate(candidates: list[PlannerCandidate]) -> PlannerCandidate | None:
    eligible = [c for c in candidates if c.feasible and c.verified and c.objective is not None and c.solver_status in ACCEPTED_STATUSES]
    if not eligible:
        return None
    eligible.sort(key=lambda c: (c.objective, 0 if c.solver_status == "OPTIMAL" else 1, PLANNER_PRIORITY.get(c.planner_name, 99)))
    return eligible[0]
