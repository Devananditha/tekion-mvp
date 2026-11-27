from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator

ALLOWED_ACTION_TYPES: frozenset[str] = frozenset(
    {
        "REASSIGN_SCHEDULE",
        "HOLD_PART",
        "RESCHEDULE_OPERATION",
        "UPDATE_PROMISE_DRAFT",
    }
)

ROLE_FREIGHT_LIMITS: dict[str, float] = {
    "workshop_controller": 100.0,
    "service_manager": 500.0,
    "fixed_ops_director": 2000.0,
}

CONSTRAINT_NAMES: dict[str, str] = {
    "C1": "Skill and certification",
    "C2": "Parts readiness",
    "C3": "Precedence",
    "C4": "Bay capability",
    "C5": "Operating calendar",
    "C6": "Technician exclusivity",
    "C7": "Bay exclusivity and physical state",
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Readiness(StrEnum):
    UNKNOWN = "UNKNOWN"
    BLOCKED = "BLOCKED"
    AT_RISK = "AT_RISK"
    READY = "READY"


class ProposalStatus(StrEnum):
    PROPOSED = "PROPOSED"
    VERIFIED = "VERIFIED"
    APPROVED = "APPROVED"
    COMMITTED = "COMMITTED"
    REJECTED = "REJECTED"
    STALE = "STALE"


class SolverEngine(StrEnum):
    CP_SAT = "CP_SAT"
    DETERMINISTIC_FALLBACK = "DETERMINISTIC_FALLBACK"


class SolverStatus(StrEnum):
    OPTIMAL = "OPTIMAL"
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    MODEL_INVALID = "MODEL_INVALID"
    UNKNOWN = "UNKNOWN"
    NOT_RUN = "NOT_RUN"


class TerminationReason(StrEnum):
    PROVEN_OPTIMAL = "PROVEN_OPTIMAL"
    TIME_LIMIT = "TIME_LIMIT"
    CANCELLED = "CANCELLED"
    DEPENDENCY_UNAVAILABLE = "DEPENDENCY_UNAVAILABLE"
    MODEL_INVALID = "MODEL_INVALID"
    NO_SOLUTION = "NO_SOLUTION"


class FallbackReason(StrEnum):
    ORTOOLS_NOT_INSTALLED = "ORTOOLS_NOT_INSTALLED"
    CP_SAT_INFEASIBLE = "CP_SAT_INFEASIBLE"
    CP_SAT_TIME_LIMIT = "CP_SAT_TIME_LIMIT"
    CP_SAT_MODEL_INVALID = "CP_SAT_MODEL_INVALID"
    CP_SAT_CANCELLED = "CP_SAT_CANCELLED"
    CP_SAT_NO_SOLUTION = "CP_SAT_NO_SOLUTION"


class SolverExecutionMetadata(BaseModel):
    engine: SolverEngine
    solver_status: SolverStatus
    termination_reason: TerminationReason
    fallback_reason: FallbackReason | None = None


class Actor(BaseModel):
    tenant_id: str = "tenant-demo"
    rooftop_id: str = "roof-demo"
    actor_id: str = "demo-manager"
    role: str = "service_manager"


class OperationPlan(BaseModel):
    operation_id: str
    repair_order_id: str
    start_min: int = Field(ge=0)
    end_min: int = Field(gt=0)
    technician_id: str
    bay_id: str
    required_skills: list[str] = Field(default_factory=list)
    required_certifications: list[str] = Field(default_factory=list)
    required_parts: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    vehicle_movable: bool = True
    physical_state: str = "STABLE"
    movement_required: bool = False
    movement_authorised: bool = False

    @property
    def duration_min(self) -> int:
        return self.end_min - self.start_min


class ProposalCreate(BaseModel):
    proposer_id: str = "recovery-engine"
    agent_type: str = "DETERMINISTIC_OPTIMISER"
    action_type: str = "REASSIGN_SCHEDULE"
    supplier_id: str | None = None
    actions: list[OperationPlan]
    source_event_ids: list[str] = Field(default_factory=list)
    expires_in_minutes: int = Field(default=30, ge=1, le=240)

    @field_validator("action_type")
    @classmethod
    def validate_action_type(cls, value: str) -> str:
        if value not in ALLOWED_ACTION_TYPES:
            raise ValueError(f"Action type {value!r} is not allow-listed")
        return value


class ApprovalRequest(BaseModel):
    decision: str = Field(pattern="^(APPROVE|REJECT)$")
    reason: str = Field(min_length=8, max_length=500)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=128)


class EventCreate(BaseModel):
    event_type: str
    target: str
    source: str = "synthetic-adapter"
    idempotency_key: str = Field(min_length=8, max_length=128)
    observed_at: datetime = Field(default_factory=utcnow)
    payload: dict[str, Any] = Field(default_factory=dict)


class ConstraintResult(BaseModel):
    constraint_id: str
    name: str
    passed: bool
    violations: list[str] = Field(default_factory=list)


class VerificationResult(BaseModel):
    proposal_id: str
    verifier_version: str = "pravex-verifier/1.0.0"
    verdict: str
    checked_state_version: int
    snapshot_hash: str
    constraints: list[ConstraintResult]
    violations: list[str] = Field(default_factory=list)
    checked_at: datetime = Field(default_factory=utcnow)


class ApiError(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
