from __future__ import annotations

from enum import Enum
import hashlib
import json
from typing import Any

from pydantic import BaseModel, Field


class PlannerStrategy(str, Enum):
    BASELINE = "baseline"
    V4_HEURISTIC = "v4_heuristic"
    V4_ENSEMBLE = "v4_ensemble"
    V4_CPSAT = "v4_cpsat"


def stable_digest(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class PlannerOptions(BaseModel):
    strategy: PlannerStrategy = PlannerStrategy.BASELINE
    time_limit_sec: float = Field(default=3.0, ge=0.1, le=30.0)
    total_time_limit_sec: float = Field(default=6.0, ge=0.2, le=60.0)
    seed: int = 20261127
    allow_fallback: bool = True


class PlanningSnapshot(BaseModel):
    tenant_id: str
    rooftop_id: str
    scenario_id: str
    schedule_version: int
    snapshot_hash: str
    read_set: dict[str, Any] = Field(default_factory=dict)
    repair_orders: list[dict[str, Any]] = Field(default_factory=list)
    operations: list[dict[str, Any]] = Field(default_factory=list)
    technicians: list[dict[str, Any]] = Field(default_factory=list)
    bays: list[dict[str, Any]] = Field(default_factory=list)
    parts: dict[str, Any] = Field(default_factory=dict)
    supplier_offers: list[dict[str, Any]] = Field(default_factory=list)
    operating_calendar: dict[str, Any] = Field(default_factory=dict)
    disruptions: list[dict[str, Any]] = Field(default_factory=list)
    frozen_assignments: list[dict[str, Any]] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    # Keep raw state & baseline_state for exact V1 parity without lossy reconstruction
    raw_state: dict[str, Any] = Field(default_factory=dict)
    baseline_state: dict[str, Any] = Field(default_factory=dict)


class CandidatePlan(BaseModel):
    planner_id: str
    planner_version: str
    strategy: PlannerStrategy
    status: str  # FEASIBLE | INFEASIBLE | ERROR
    feasible: bool
    assignments: list[dict[str, Any]] = Field(default_factory=list)
    unassigned_jobs: list[str] = Field(default_factory=list)
    selected_supplier: dict[str, Any] | None = None
    accepted_offers: list[dict[str, Any]] = Field(default_factory=list)
    pareto_frontier: list[dict[str, Any]] = Field(default_factory=list)
    rejected_offers: list[dict[str, Any]] = Field(default_factory=list)
    objective_components: list[dict[str, Any]] | dict[str, Any] = Field(default_factory=list)
    ledger: dict[str, Any] | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    seed: int = 20261127
    runtime_ms: float = 0.0
    solver_status: str = "NOT_RUN"
    termination_reason: str = "UNKNOWN"
    fallback_reason: str | None = None
    no_recovery_reason: str | None = None
    reason: str | None = None
    diagnostics: dict[str, Any] = Field(default_factory=dict)
    input_snapshot_hash: str
    raw_recovery: dict[str, Any] = Field(default_factory=dict)


class ValidationResult(BaseModel):
    valid: bool
    violations: list[dict[str, Any]] = Field(default_factory=list)
    checked_constraints: list[dict[str, Any]] = Field(default_factory=list)
    verifier_version: str = "verifier-c1-c7-v1"
    validation_hash: str
    input_snapshot_hash: str


class EvaluationResult(BaseModel):
    snapshot_hash: str
    schedule_version: int
    scenario_id: str
    candidate: CandidatePlan
    validation: ValidationResult
    decision_factors: dict[str, Any] = Field(default_factory=dict)


class ShadowComparison(BaseModel):
    snapshot_hash: str
    schedule_version: int
    scenario_id: str
    baseline: EvaluationResult
    v4: EvaluationResult
    comparison: dict[str, Any] = Field(default_factory=dict)
