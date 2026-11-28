from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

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


class VerifyProposalResponse(VerificationResult):
    model_config = ConfigDict(extra="allow")

    identity_adapter: str


class ApiError(BaseModel):
    model_config = ConfigDict(extra="allow")

    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    status: str
    service: str
    mode: str


class RooftopStateResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    scenario_id: str
    state_version: int
    snapshot_hash: str
    identity_adapter: str
    repair_orders: list[dict[str, Any]]
    technicians: list[dict[str, Any]]
    bays: list[dict[str, Any]]
    supplier_offers: list[dict[str, Any]]
    disruptions: list[dict[str, Any]]
    readiness: list[dict[str, Any]]
    evidence_label: str


class MetricsResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    scenario_id: str
    currency: str
    currency_code: Literal["INR", "USD"]
    state_version: int
    original_promise_min: int
    baseline_completion_min: int
    recovered_completion_min: int
    completion_earlier_min: int
    minutes_early_vs_promise: int
    heavy_bay_blocked_before_min: int
    heavy_bay_blocked_after_min: int
    heavy_bay_blocked_avoided_min: int
    active_ro_count: int
    active_bay_count: int
    on_time_promise_pct_before: float
    on_time_promise_pct_after: float
    bay_utilization_pct_before: float
    bay_utilization_pct_after: float
    evidence: str
    ledger: dict[str, Any]
    recommended_plan: dict[str, Any] | None = None


class BlastRadiusResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    scenario_id: str
    state_version: int
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    summary: dict[str, int]


class ProposalResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    proposal_id: str
    tenant_id: str
    rooftop_id: str
    action_type: str
    supplier_id: str | None = None
    source_event_ids: list[str]
    actions: list[dict[str, Any]]
    read_set: dict[str, Any]
    status: str
    engine: str
    solver_status: str
    termination_reason: str
    fallback_reason: str | None = None
    recovery: dict[str, Any]
    verification: dict[str, Any] | None = None


class ApproveResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    status: str
    proposal_id: str
    duplicate: bool = False
    identity_adapter: str
    committed: bool | None = None
    state_version: int | None = None
    outbox_status: str | None = None
    outbox_count: int | None = None
    outbox_action_types: list[str] | None = None


class AgentArenaResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    scenario_id: str
    barrier_used: bool
    initial_state_version: int
    committed_state_version: int
    contention: dict[str, Any]
    winner: dict[str, Any]
    loser: dict[str, Any]
    replan: dict[str, Any]
    steps: list[dict[str, Any]]
    replay_steps: list[dict[str, Any]]
    agent_a: dict[str, Any]
    agent_b: dict[str, Any]
    agent_b_replanned: dict[str, Any]


class AuditVerifyChainResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    valid: bool
    checked_records: int
    broken_at_id: int | None = None
    broken_audit_id: str | None = None
    head_hash: str
    scope: str
    seal_mode: str


class IntakeExtractResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    status: Literal["EXTRACTED", "ABSTAINED"]
    abstention_reason: str | None = None
    abstention_detail: str | None = None
    extractor_mode: str
    model_version: str
    confidence: float
    content_hash: str
    scenario_id: str
    candidate_event: dict[str, Any] | None = None
    evidence_spans: list[dict[str, Any]]
    validation_checks: list[dict[str, Any]]
    requires_human_confirmation: bool
    commit_authority: bool
    synthetic: bool


class IntakeConfirmResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    duplicate: bool
    event: dict[str, Any]
    state_version: int | None = None
    extractor_mode: str
    model_version: str
    content_hash: str


class CustomerTrackerResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    scenario_id: str
    currency: Literal["INR", "USD"]
    state_version: int
    read_only: bool
    commit_authority: bool
    synthetic: bool
    pii_present: bool
    vehicle_token: str
    ro_id: str
    stage_timeline: list[dict[str, Any]]
    promise_card: dict[str, Any]
    handover: dict[str, Any]


class BenchmarkReportResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    benchmark_id: str
    synthetic: bool
    currency: Literal["INR", "USD"]
    seeds_per_family: int
    total_scenarios: int
    families: dict[str, Any]


class CarryoverReportResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    simulation_id: str
    synthetic: bool
    currency: Literal["INR", "USD"]
    days_simulated: int
    total_ros_processed: int
    fifo: dict[str, Any]
    pravex_integrated: dict[str, Any]
    timeline: list[dict[str, Any]]
