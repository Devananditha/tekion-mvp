from __future__ import annotations

from typing import Protocol

from app.planning.contracts import CandidatePlan, PlannerOptions, PlanningSnapshot


class PlannerPort(Protocol):
    planner_id: str
    planner_version: str

    def plan(self, snapshot: PlanningSnapshot, options: PlannerOptions) -> CandidatePlan:
        """Produce a non-authoritative CandidatePlan from an immutable PlanningSnapshot."""
        ...
