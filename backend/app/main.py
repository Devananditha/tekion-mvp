from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.domain.models import (
    ALLOWED_ACTION_TYPES,
    ROLE_FREIGHT_LIMITS,
    Actor,
    AgentArenaResponse,
    ApiError,
    ApprovalRequest,
    ApproveResponse,
    AuditVerifyChainResponse,
    BenchmarkReportResponse,
    BlastRadiusResponse,
    CustomerTrackerResponse,
    EventCreate,
    HealthResponse,
    IntakeConfirmResponse,
    IntakeExtractResponse,
    MetricsResponse,
    ProposalCreate,
    ProposalResponse,
    RooftopStateResponse,
    VerifyProposalResponse,
)
from app.domain.scenario import SCENARIO_ID, snapshot_hash
from app.services.arena import build_read_set, run_agent_arena
from app.services.baselines import run_baseline_comparison
from app.services.benchmark import build_datagen_distributions
from app.services.customer_tracker import build_customer_tracker, list_customer_vehicles
from app.services.explainer import explain_proposal
from app.services.impact import calculate_impact
from app.services.intake import evaluate_intake_dataset, extract_supplier_event, load_intake_dataset
from app.services.ledger import (
    compute_india_rooftop_model,
    objective_components_summary,
    orders_to_baseline_actions,
    reconcile_decision_ledger,
    scenario_currency,
)
from app.services.readiness import build_blast_radius_graph, evaluate_all
from app.services.recovery import create_recovery
from app.services.store import (
    IDENTITY_ADAPTER_LABEL,
    KNOWN_SCENARIOS,
    Store,
    detect_read_set_mismatches,
)
from app.services.verifier import verify_actions
from app.services.dataset import generate_rooftop, validate_rooftop
from app.services.dataset_provider import DatasetProfileError, DatasetProvider
from app.services.scale_test import run_scale_test
from app.api_v2 import build_router as build_v2_router
from app.planning import PlannerOptions, PlannerStrategy, RecoveryApplicationService

ROLE_FREIGHT_LIMITS_INR: dict[str, float] = {
    "workshop_controller": 1500.0,
    "service_manager": 12000.0,
    "fixed_ops_director": 50000.0,
}


class IntakeExtractRequest(BaseModel):
    raw_text: str


class IntakeConfirmRequest(BaseModel):
    raw_text: str
    idempotency_key: str = Field(min_length=8, max_length=128)
    candidate_event: dict
    human_edits: dict = Field(default_factory=dict)


class ImpactCalculateRequest(BaseModel):
    preset: str = "w1_base"
    ro_per_year: int | None = Field(default=None, ge=100, le=100000)
    stall_rate: float | None = Field(default=None, ge=0.0, le=0.5)
    working_days_per_year: int | None = Field(default=None, ge=1, le=365)
    bay_hour_contribution_inr: float | None = Field(default=None, ge=0.0)
    handling_cost_per_stall_inr: float | None = Field(default=None, ge=0.0)
    paid_work_backfill_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    enable_secondary_levers: bool | None = None
    recurring_software_cost_inr: float | None = Field(default=None, ge=0.0)
    one_time_setup_cost_inr: float | None = Field(default=None, ge=0.0)


class EvaluateRecoveryRequest(BaseModel):
    planner_strategy: PlannerStrategy = PlannerStrategy.BASELINE
    time_limit_sec: float = Field(default=3.0, ge=0.1, le=30.0)
    total_time_limit_sec: float = Field(default=6.0, ge=0.2, le=60.0)
    seed: int = 20261127
    allow_fallback: bool = True


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(encoded + padding)


def issue_signed_actor_token(payload: dict, secret: str, *, ttl_seconds: int = 3600) -> str:
    claims = dict(payload)
    if "exp" not in claims:
        claims["exp"] = int(time.time()) + int(ttl_seconds)
    body_b64 = _b64url_encode(
        json.dumps(claims, sort_keys=True, separators=(",", ":")).encode("utf-8")
    )
    sig = hmac.new(secret.encode("utf-8"), body_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{body_b64}.{_b64url_encode(sig)}"


def verify_signed_actor_token(token: str, secret: str) -> dict:
    parts = token.split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise ValueError("MALFORMED_TOKEN")
    body_b64, sig_b64 = parts
    expected_sig = hmac.new(secret.encode("utf-8"), body_b64.encode("ascii"), hashlib.sha256).digest()
    provided_sig = _b64url_decode(sig_b64)
    if not hmac.compare_digest(expected_sig, provided_sig):
        raise ValueError("INVALID_SIGNATURE")
    claims = json.loads(_b64url_decode(body_b64).decode("utf-8"))
    if not isinstance(claims, dict):
        raise ValueError("INVALID_CLAIMS")
    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or float(exp) < time.time():
        raise ValueError("TOKEN_EXPIRED")
    for required in ("tenant_id", "rooftop_id", "actor_id", "role"):
        if not claims.get(required):
            raise ValueError(f"MISSING_CLAIM:{required}")
    return claims


def active_identity_adapter_label() -> str:
    if os.getenv("PRAVEX_AUTH_SECRET"):
        return "hmac_signed_bearer_token"
    return IDENTITY_ADAPTER_LABEL


def actor_context(
    x_tenant_id: str = Header(default="tenant-demo"),
    x_rooftop_id: str = Header(default="roof-demo"),
    x_actor_id: str = Header(default="demo-manager"),
    x_role: str = Header(default="service_manager"),
    authorization: str | None = Header(default=None),
) -> Actor:
    auth_secret = os.getenv("PRAVEX_AUTH_SECRET")
    if auth_secret:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(
                401,
                detail={"code": "UNAUTHENTICATED", "message": "Signed bearer token required"},
            )
        token = authorization[len("Bearer ") :].strip()
        try:
            claims = verify_signed_actor_token(token, auth_secret)
        except Exception as exc:
            raise HTTPException(
                401,
                detail={"code": "INVALID_OR_EXPIRED_TOKEN", "message": f"Invalid signed actor token: {exc}"},
            ) from exc
        tenant_id = str(claims["tenant_id"])
        rooftop_id = str(claims["rooftop_id"])
        if tenant_id != "tenant-demo" or rooftop_id != "roof-demo":
            raise HTTPException(
                403,
                detail={
                    "code": "TENANT_SCOPE_DENIED",
                    "message": "This synthetic build exposes only tenant-demo / roof-demo",
                },
            )
        return Actor(
            tenant_id=tenant_id,
            rooftop_id=rooftop_id,
            actor_id=str(claims["actor_id"]),
            role=str(claims["role"]),
        )

    expected = os.getenv("PRAVEX_API_TOKEN")
    if expected and authorization != f"Bearer {expected}":
        raise HTTPException(401, detail={"code": "UNAUTHENTICATED", "message": "Valid bearer token required"})
    if x_tenant_id != "tenant-demo" or x_rooftop_id != "roof-demo":
        raise HTTPException(
            403,
            detail={
                "code": "TENANT_SCOPE_DENIED",
                "message": "This synthetic build exposes only tenant-demo / roof-demo",
            },
        )
    return Actor(tenant_id=x_tenant_id, rooftop_id=x_rooftop_id, actor_id=x_actor_id, role=x_role)


def _require_privileged_role(actor: Actor) -> None:
    if actor.role not in ROLE_FREIGHT_LIMITS:
        raise HTTPException(
            403,
            detail={
                "code": "AUTHORITY_DENIED",
                "message": f"Role {actor.role!r} lacks operational mutation authority",
            },
        )


def _read_set(state: dict) -> dict:
    return build_read_set(state)


@lru_cache(maxsize=4)
def _synthetic_6day_history(reference_scenario: str) -> list[dict]:
    """Generate 6 deterministic pre-disruption working days scoped cleanly to the active scenario scale."""
    if reference_scenario == SCENARIO_ID:
        s_math_seed_series = (
            ("2026-11-11", "11-11", 1, 0, 0, 2),
            ("2026-11-12", "11-12", 0, 1, 0, 1),
            ("2026-11-13", "11-13", 1, 0, 0, 2),
            ("2026-11-14", "11-14", 0, 0, 1, 2),
            ("2026-11-15", "11-15", 1, 0, 0, 1),
            ("2026-11-16", "11-16", 0, 1, 0, 2),
        )
        return [
            {
                "date": date_str,
                "label": label,
                "parts_delay": pd,
                "tech_absence": ta,
                "bay_outage": bo,
                "blocked_ro_count": blocked,
                "source": "synthetic_s_math_history",
            }
            for date_str, label, pd, ta, bo, blocked in s_math_seed_series
        ]

    from app.datagen.generator import build_day

    families = ("PARTS_DELAY", "TECH_ABSENCE", "BAY_OUTAGE", "PARTS_DELAY", "BAY_OUTAGE", "TECH_ABSENCE")
    dates = ("2026-11-18", "2026-11-19", "2026-11-20", "2026-11-21", "2026-11-23", "2026-11-24")
    history: list[dict] = []
    for idx, (date_str, fam) in enumerate(zip(dates, families)):
        day = build_day(20261118 + idx, disruption_family=fam)
        disr = day.get("disruptions", [])
        blocked_ros = sum(1 for o in day.get("repair_orders", []) if o.get("status") == "WAITING_PARTS")
        history.append(
            {
                "date": date_str,
                "label": date_str[5:],
                "parts_delay": sum(1 for d in disr if d.get("type") == "PARTS_DELAY"),
                "tech_absence": sum(1 for d in disr if d.get("type") == "TECH_ABSENCE"),
                "bay_outage": sum(1 for d in disr if d.get("type") == "BAY_OUTAGE"),
                "blocked_ro_count": blocked_ros,
                "source": "synthetic_datagen_history",
            }
        )
    return history


def _reconcile_current_ledger_with_preview(
    store: Store,
    tenant_id: str,
    *,
    snapshot_bundle: tuple[dict, dict, dict | None] | None = None,
    preview_cache: dict | None = None,
) -> tuple[dict, dict | None]:
    """Compute canonical ledger against immutable initial baseline and return cached/recomputed recovery preview."""
    state, baseline_state, committed = snapshot_bundle or store.get_consistent_snapshots(tenant_id)
    baseline_actions = orders_to_baseline_actions(baseline_state)
    if committed:
        recovered_actions = committed["actions"]
        supplier = (committed.get("recovery") or {}).get("selected_supplier")
        ledger = reconcile_decision_ledger(
            committed.get("baseline_snapshot") or baseline_state,
            baseline_actions,
            recovered_actions,
            selected_supplier=supplier,
            baseline_state=baseline_state,
        )
        return ledger, committed.get("recovery")

    cache_key = (
        tenant_id,
        str(state.get("scenario_id", SCENARIO_ID)),
        int(state.get("state_version", 1)),
        str(state.get("snapshot_hash") or snapshot_hash(state)),
        str(baseline_state.get("snapshot_hash") or snapshot_hash(baseline_state)),
    )
    if preview_cache is not None and cache_key in preview_cache:
        return preview_cache[cache_key]

    recovery = create_recovery(state, baseline_state=baseline_state)
    if recovery.get("status") == "FEASIBLE" and recovery.get("ledger"):
        out = (recovery["ledger"], recovery)
    else:
        ledger = reconcile_decision_ledger(
            state,
            baseline_actions,
            orders_to_baseline_actions(state),
            selected_supplier=None,
            baseline_state=baseline_state,
        )
        out = (ledger, recovery)
    if preview_cache is not None:
        if len(preview_cache) >= 32:
            preview_cache.clear()
        preview_cache[cache_key] = out
    return out


def _reconcile_current_ledger(
    store: Store,
    tenant_id: str,
    *,
    snapshot_bundle: tuple[dict, dict, dict | None] | None = None,
    preview_cache: dict | None = None,
) -> dict:
    ledger, _ = _reconcile_current_ledger_with_preview(
        store, tenant_id, snapshot_bundle=snapshot_bundle, preview_cache=preview_cache
    )
    return ledger


def create_app(store: Store | None = None) -> FastAPI:
    store = store or Store()
    preview_cache: dict = {}
    app = FastAPI(
        title="PRAVEX API",
        version="0.1.0",
        description="Synthetic service recovery and guarded-execution platform. Host DMS remains authoritative.",
    )
    app.state.store = store
    planning_service = RecoveryApplicationService()
    app.state.planning_service = planning_service
    max_scale_concurrency = int(os.getenv("PRAVEX_SCALE_MAX_CONCURRENT", "2"))
    if not 1 <= max_scale_concurrency <= 8:
        raise ValueError("PRAVEX_SCALE_MAX_CONCURRENT must be between 1 and 8")
    app.state.scale_semaphore = threading.BoundedSemaphore(max_scale_concurrency)
    cors_regex = os.getenv(
        "PRAVEX_CORS_ORIGIN_REGEX",
        r"^https?://(localhost|127\.0\.0\.1|\[::1\]|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|192\.168\.\d+\.\d+)(:\d+)?$",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=os.getenv("PRAVEX_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(","),
        allow_origin_regex=cors_regex or None,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Tenant-ID",
            "X-Rooftop-ID",
            "X-Actor-ID",
            "X-Role",
            "X-Idempotency-Key",
        ],
    )

    # Mount the Planner v3 / Engine v2 router (rooftop sessions, disruption, recovery, arena)
    v2_router = build_v2_router(actor_context)
    app.include_router(v2_router)

    @app.get("/api/v1/datasets/bengaluru")
    def bengaluru_dataset(actor: Actor = Depends(actor_context)):
        dataset = generate_rooftop()
        quality = validate_rooftop(dataset)
        return {**dataset, "quality": quality}

    @app.get("/api/v1/datasets/scale")
    def scale_dataset(
        order_count: int = 5000,
        seed: int = 20261128,
        limit: int = 500,
        offset: int = 0,
        actor: Actor = Depends(actor_context),
    ):
        if order_count < 1 or order_count > 10000:
            raise HTTPException(422, detail={"code": "DATASET_SIZE_OUT_OF_RANGE", "message": "order_count must be between 1 and 10000"})
        if limit < 1 or limit > 1000 or offset < 0:
            raise HTTPException(422, detail={"code": "INVALID_PAGE", "message": "limit must be 1..1000 and offset must be non-negative"})
        if not app.state.scale_semaphore.acquire(blocking=False):
            raise HTTPException(429, detail={"code": "SCALE_CAPACITY_BUSY", "message": "Scale workload capacity is busy; retry shortly"}, headers={"Retry-After": "2"})
        try:
            from app.services.dataset import generate_scale_rooftop
            dataset = generate_scale_rooftop(order_count=order_count, seed=seed)
            quality = validate_rooftop(dataset)
            if not quality["valid"]:
                raise HTTPException(500, detail={"code": "GENERATED_DATASET_INVALID", "message": "Generated scale dataset failed validation"})
            records = dataset.pop("repair_orders")
            page = records[offset : offset + limit]
            return {
                **dataset,
                "repair_orders": page,
                "quality": quality,
                "pagination": {
                    "total": order_count,
                    "limit": limit,
                    "offset": offset,
                    "returned": len(page),
                    "has_next": offset + len(page) < order_count,
                },
            }
        except ValueError as exc:
            raise HTTPException(422, detail={"code": "INVALID_SCALE_DATASET_REQUEST", "message": str(exc)}) from exc
        finally:
            app.state.scale_semaphore.release()

    @app.post("/api/v1/scale-tests/run")
    def scale_test(order_count: int = 5000, seed: int = 20261128, actor: Actor = Depends(actor_context)):
        if order_count < 1 or order_count > 10000:
            raise HTTPException(422, detail={"code": "SCALE_SIZE_OUT_OF_RANGE", "message": "order_count must be between 1 and 10000"})
        if not app.state.scale_semaphore.acquire(blocking=False):
            raise HTTPException(429, detail={"code": "SCALE_CAPACITY_BUSY", "message": "Scale workload capacity is busy; retry shortly"}, headers={"Retry-After": "2"})
        try:
            return run_scale_test(order_count=order_count, seed=seed)
        except ValueError as exc:
            raise HTTPException(422, detail={"code": "SCALE_TEST_INVALID", "message": str(exc)}) from exc
        finally:
            app.state.scale_semaphore.release()

    @app.get("/health", response_model=HealthResponse)
    def health():
        return {"status": "ok", "service": "pravex-api", "mode": "synthetic-demo"}

    @app.get("/api/v1/dataset-profile")
    def get_dataset_profile(actor: Actor = Depends(actor_context)):
        try:
            provider = DatasetProvider()
            manifest = provider.get_manifest()
            return {
                "profile": provider.profile,
                "data_root": str(provider.data_root),
                "manifest": manifest,
            }
        except DatasetProfileError as exc:
            raise HTTPException(
                422,
                detail={"code": "DATASET_PROFILE_ERROR", "message": str(exc)},
            ) from exc

    @app.get("/api/v1/advanced-dataset/orders")
    def get_advanced_dataset_orders(
        offset: int = 0,
        limit: int = 100,
        dealership_id: str | None = None,
        status: str | None = None,
        actor: Actor = Depends(actor_context),
    ):
        if limit < 1 or limit > 1000 or offset < 0:
            raise HTTPException(422, detail={"code": "INVALID_PAGE", "message": "limit 1..1000, offset >= 0"})
        try:
            provider = DatasetProvider()
            return provider.query_repair_orders(
                offset=offset, limit=limit, dealership_id=dealership_id, status=status
            )
        except DatasetProfileError as exc:
            raise HTTPException(
                422,
                detail={"code": "DATASET_PROFILE_ERROR", "message": str(exc)},
            ) from exc

    @app.get("/api/v1/advanced-dataset/scenarios")
    def get_advanced_dataset_scenarios(actor: Actor = Depends(actor_context)):
        try:
            provider = DatasetProvider()
            return {
                "profile": provider.profile,
                "scenarios": provider.list_advanced_scenarios(),
            }
        except DatasetProfileError as exc:
            raise HTTPException(
                422,
                detail={"code": "DATASET_PROFILE_ERROR", "message": str(exc)},
            ) from exc

    @app.get(
        "/api/v1/state",
        response_model=RooftopStateResponse,
        responses={401: {"model": ApiError}, 403: {"model": ApiError}},
    )
    def get_state(actor: Actor = Depends(actor_context)):
        state = store.get_state(actor.tenant_id)
        return {
            **state,
            "readiness": evaluate_all(state),
            "identity_adapter": active_identity_adapter_label(),
        }

    @app.post("/api/v1/readiness/evaluate")
    def readiness(actor: Actor = Depends(actor_context)):
        state = store.get_state(actor.tenant_id)
        return {"state_version": state["state_version"], "results": evaluate_all(state)}

    @app.post("/api/v1/events")
    def ingest_event(body: EventCreate, actor: Actor = Depends(actor_context)):
        _require_privileged_role(actor)
        try:
            return store.ingest_event(actor.tenant_id, body.model_dump(mode="json"))
        except ValueError as exc:
            if str(exc) == "IDEMPOTENCY_CONFLICT":
                raise HTTPException(
                    409,
                    detail={
                        "code": "IDEMPOTENCY_CONFLICT",
                        "message": "Idempotency key already used for a different event payload",
                    },
                ) from exc
            raise

    @app.post("/api/v1/recovery/evaluate")
    def evaluate_recovery(body: EvaluateRecoveryRequest, actor: Actor = Depends(actor_context)):
        _require_privileged_role(actor)
        state = store.get_state(actor.tenant_id)
        baseline_state = store.get_baseline_state(actor.tenant_id)
        snap = planning_service.build_snapshot(
            tenant_id=actor.tenant_id,
            rooftop_id=actor.rooftop_id,
            state=state,
            baseline_state=baseline_state,
        )
        ev = planning_service.evaluate(
            snap,
            PlannerOptions(
                strategy=body.planner_strategy,
                time_limit_sec=body.time_limit_sec,
                total_time_limit_sec=body.total_time_limit_sec,
                seed=body.seed,
                allow_fallback=body.allow_fallback,
            ),
        )
        return ev.model_dump(mode="json")

    @app.get("/api/v1/recovery/shadow-compare")
    def shadow_compare_recovery(
        planner_strategy: PlannerStrategy = PlannerStrategy.V4_ENSEMBLE,
        time_limit_sec: float = 3.0,
        seed: int = 20261127,
        actor: Actor = Depends(actor_context),
    ):
        _require_privileged_role(actor)
        state = store.get_state(actor.tenant_id)
        baseline_state = store.get_baseline_state(actor.tenant_id)
        snap = planning_service.build_snapshot(
            tenant_id=actor.tenant_id,
            rooftop_id=actor.rooftop_id,
            state=state,
            baseline_state=baseline_state,
        )
        cmp_res = planning_service.compare_shadow(
            snap,
            PlannerOptions(
                strategy=planner_strategy,
                time_limit_sec=time_limit_sec,
                seed=seed,
                allow_fallback=False,
            ),
        )
        return cmp_res.model_dump(mode="json")

    @app.post(
        "/api/v1/recovery/proposals",
        response_model=ProposalResponse,
        responses={401: {"model": ApiError}, 403: {"model": ApiError}, 422: {"model": ApiError}},
    )
    def recovery_proposal(
        planner_strategy: PlannerStrategy = PlannerStrategy.BASELINE,
        actor: Actor = Depends(actor_context),
    ):
        _require_privileged_role(actor)
        state = store.get_state(actor.tenant_id)
        baseline_state = store.get_baseline_state(actor.tenant_id)
        snap = planning_service.build_snapshot(
            tenant_id=actor.tenant_id,
            rooftop_id=actor.rooftop_id,
            state=state,
            baseline_state=baseline_state,
        )
        ev = planning_service.evaluate(
            snap,
            PlannerOptions(strategy=planner_strategy, allow_fallback=True),
            baseline_fn=create_recovery,
        )
        cand = ev.candidate
        result = cand.raw_recovery or {
            "status": cand.status,
            "engine": cand.planner_id,
            "solver_status": cand.solver_status,
            "termination_reason": cand.termination_reason,
            "fallback_reason": cand.fallback_reason,
            "no_recovery_reason": cand.no_recovery_reason,
            "reason": cand.reason,
            "rejected_offers": cand.rejected_offers,
            "actions": cand.assignments,
            "selected_supplier": cand.selected_supplier,
            "ledger": cand.ledger,
        }
        result = {
            **result,
            "planner_id": cand.planner_id,
            "planner_version": cand.planner_version,
            "planner_strategy": cand.strategy.value,
            "input_snapshot_hash": cand.input_snapshot_hash,
            "validation_hash": ev.validation.validation_hash,
            "decision_factors": ev.decision_factors,
        }
        if result["status"] != "FEASIBLE":
            raise HTTPException(
                422,
                detail={
                    "code": "RECOVERY_INFEASIBLE",
                    "no_recovery_reason": result.get("no_recovery_reason", "NO_FEASIBLE_SCHEDULE"),
                    "engine": result.get("engine"),
                    "solver_status": result.get("solver_status"),
                    "termination_reason": result.get("termination_reason"),
                    "fallback_reason": result.get("fallback_reason"),
                    "message": result.get("reason") or "Recovery infeasible",
                    "rejected_offers": result.get("rejected_offers", []),
                },
            )
        proposal_id = str(uuid4())
        source_ids = [d["event_id"] for d in state.get("disruptions", [])] or ["EVT-SOLENOID-DELAY"]
        selected_supplier = result.get("selected_supplier")
        body = ProposalCreate(
            supplier_id=selected_supplier["supplier_id"] if selected_supplier else None,
            source_event_ids=source_ids,
            actions=result["actions"],
        )
        read_set = _read_set(state)
        payload = {
            "proposal_id": proposal_id,
            "proposer_id": body.proposer_id,
            "agent_type": body.agent_type,
            "tenant_id": actor.tenant_id,
            "rooftop_id": actor.rooftop_id,
            "action_type": body.action_type,
            "supplier_id": body.supplier_id,
            "supplier_ids": result.get("selected_supplier_ids"),
            "source_event_ids": body.source_event_ids,
            "actions": [x.model_dump() for x in body.actions],
            "baseline_snapshot": state,
            "read_set": read_set,
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=body.expires_in_minutes)).isoformat(),
            "policy_version": "demo-policy/1.0",
            "status": "PROPOSED",
            "engine": result["engine"],
            "solver_status": result["solver_status"],
            "termination_reason": result["termination_reason"],
            "fallback_reason": result["fallback_reason"],
            "recovery": result,
            "verification": None,
            "approval": None,
        }
        store.save_proposal(payload)
        store.add_audit(
            actor.tenant_id,
            proposal_id,
            "PROPOSAL_CREATED",
            actor.model_dump(),
            {
                "engine": result["engine"],
                "planner_id": cand.planner_id,
                "planner_version": cand.planner_version,
                "planner_strategy": cand.strategy.value,
                "input_snapshot_hash": cand.input_snapshot_hash,
                "validation_hash": ev.validation.validation_hash,
                "solver_status": result["solver_status"],
                "termination_reason": result["termination_reason"],
                "fallback_reason": result["fallback_reason"],
                "snapshot_hash": read_set["snapshot_hash"],
            },
        )
        return payload

    @app.post(
        "/api/v1/proposals/{proposal_id}/verify",
        response_model=VerifyProposalResponse,
        responses={401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError}, 409: {"model": ApiError}},
    )
    def verify_proposal(proposal_id: str, actor: Actor = Depends(actor_context)):
        _require_privileged_role(actor)
        proposal = store.get_proposal(proposal_id)
        if not proposal or proposal["tenant_id"] != actor.tenant_id:
            raise HTTPException(404, detail={"code": "PROPOSAL_NOT_FOUND", "message": "Proposal not found"})
        state = store.get_state(actor.tenant_id)
        mismatches = detect_read_set_mismatches(state, proposal["read_set"])
        if state["state_version"] != proposal["read_set"]["state_version"] or mismatches:
            raise HTTPException(
                409,
                detail={
                    "code": "STALE_READ_SET",
                    "occ_code": "OCC_VERSION_MISMATCH",
                    "message": "State changed since this proposal was generated; re-plan required",
                    "entity_mismatches": mismatches,
                },
            )
        result = verify_actions(
            proposal_id,
            proposal["actions"],
            state,
            proposal.get("supplier_id"),
            supplier_ids=proposal.get("supplier_ids"),
        )
        proposal["verification"] = result.model_dump(mode="json")
        proposal["status"] = "VERIFIED" if result.verdict == "PASS" else "REJECTED"
        store.update_proposal(proposal)
        store.add_audit(
            actor.tenant_id,
            proposal_id,
            "PROPOSAL_VERIFIED",
            actor.model_dump(),
            result.model_dump(mode="json"),
        )
        return {**result.model_dump(mode="json"), "identity_adapter": active_identity_adapter_label()}

    @app.post(
        "/api/v1/proposals/{proposal_id}/approve",
        response_model=ApproveResponse,
        responses={
            401: {"model": ApiError},
            403: {"model": ApiError},
            404: {"model": ApiError},
            409: {"model": ApiError},
            422: {"model": ApiError},
        },
    )
    def approve_proposal(
        proposal_id: str,
        body: ApprovalRequest,
        actor: Actor = Depends(actor_context),
        x_idempotency_key: str | None = Header(default=None),
    ):
        # Step 1 — ADMIT: proposal existence, tenant/rooftop scope, allow-list, provenance, idempotency, expiry.
        proposal = store.get_proposal(proposal_id)
        if not proposal or proposal["tenant_id"] != actor.tenant_id:
            raise HTTPException(404, detail={"code": "PROPOSAL_NOT_FOUND", "message": "Proposal not found"})
        if proposal.get("rooftop_id") != actor.rooftop_id:
            store.add_audit(
                actor.tenant_id,
                proposal_id,
                "TENANT_SCOPE_DENIED",
                actor.model_dump(),
                {"expected_rooftop_id": proposal.get("rooftop_id"), "actor_rooftop_id": actor.rooftop_id},
            )
            raise HTTPException(
                403,
                detail={"code": "TENANT_SCOPE_DENIED", "message": "Cross-rooftop proposal approval rejected"},
            )
        if proposal.get("action_type") not in ALLOWED_ACTION_TYPES:
            store.add_audit(
                actor.tenant_id,
                proposal_id,
                "ACTION_NOT_ALLOW_LISTED",
                actor.model_dump(),
                {"action_type": proposal.get("action_type")},
            )
            raise HTTPException(
                422,
                detail={
                    "code": "ACTION_NOT_ALLOW_LISTED",
                    "message": f"Action {proposal.get('action_type')!r} is not allow-listed",
                },
            )
        if not proposal.get("source_event_ids"):
            store.add_audit(
                actor.tenant_id,
                proposal_id,
                "MISSING_EVENT_PROVENANCE",
                actor.model_dump(),
                {"reason": "Proposal lacks source event provenance"},
            )
            raise HTTPException(
                422,
                detail={"code": "MISSING_EVENT_PROVENANCE", "message": "Proposal lacks source event provenance"},
            )

        idem_key = body.idempotency_key or x_idempotency_key
        if idem_key:
            prior_idem = store.get_approval_idempotency(actor.tenant_id, idem_key)
            if prior_idem:
                if prior_idem["proposal_id"] == proposal_id and prior_idem["decision"] == body.decision:
                    return {
                        **prior_idem["response"],
                        "duplicate": True,
                        "identity_adapter": IDENTITY_ADAPTER_LABEL,
                    }
                store.add_audit(
                    actor.tenant_id,
                    proposal_id,
                    "IDEMPOTENCY_CONFLICT_REJECTED",
                    actor.model_dump(),
                    {"idempotency_key": idem_key, "prior_proposal_id": prior_idem["proposal_id"]},
                )
                raise HTTPException(
                    409,
                    detail={
                        "code": "IDEMPOTENCY_CONFLICT",
                        "message": "Idempotency key already used for a different proposal or decision",
                    },
                )

        if proposal["status"] in {"COMMITTED", "REJECTED", "STALE"}:
            store.add_audit(
                actor.tenant_id,
                proposal_id,
                "INVALID_PROPOSAL_STATE_REJECTED",
                actor.model_dump(),
                {"proposal_status": proposal["status"]},
            )
            raise HTTPException(
                409,
                detail={"code": "INVALID_PROPOSAL_STATE", "message": f"Proposal is {proposal['status']}"},
            )
        if datetime.fromisoformat(proposal["expires_at"]) < datetime.now(timezone.utc):
            store.add_audit(
                actor.tenant_id,
                proposal_id,
                "PROPOSAL_EXPIRED_REJECTED",
                actor.model_dump(),
                {"expires_at": proposal["expires_at"]},
            )
            raise HTTPException(
                409,
                detail={"code": "PROPOSAL_EXPIRED", "message": "Proposal expired; re-plan required"},
            )

        # Step 2 — VERIFY (for APPROVE): rebuild context server-side from claimed snapshot & run C1-C7.
        verification_snapshot = proposal.get("baseline_snapshot") or store.get_state(actor.tenant_id)
        if snapshot_hash(verification_snapshot) != proposal["read_set"]["snapshot_hash"]:
            store.add_audit(
                actor.tenant_id,
                proposal_id,
                "SNAPSHOT_HASH_MISMATCH_REJECTED",
                actor.model_dump(),
                {"expected_hash": proposal["read_set"]["snapshot_hash"]},
            )
            raise HTTPException(
                422,
                detail={
                    "code": "SNAPSHOT_HASH_MISMATCH",
                    "message": "Proposal snapshot digest failed integrity validation",
                },
            )

        verification = None
        if body.decision == "APPROVE":
            verification = verify_actions(
                proposal_id,
                proposal["actions"],
                verification_snapshot,
                proposal.get("supplier_id"),
                supplier_ids=proposal.get("supplier_ids"),
            )
            proposal["verification"] = verification.model_dump(mode="json")
            if verification.verdict != "PASS":
                proposal["status"] = "REJECTED"
                store.update_proposal(proposal)
                store.add_audit(
                    actor.tenant_id,
                    proposal_id,
                    "VERIFICATION_FAILED",
                    actor.model_dump(),
                    verification.model_dump(mode="json"),
                )
                raise HTTPException(
                    422,
                    detail={
                        "code": "VERIFICATION_FAILED",
                        "message": "Independent C1–C7 verification failed",
                        "violations": verification.violations,
                    },
                )

        # Step 3 — AUTHORISE: role allow-list, spending policy limit, human decision + reason + timestamp.
        if actor.role not in ROLE_FREIGHT_LIMITS:
            store.add_audit(
                actor.tenant_id,
                proposal_id,
                "AUTHORITY_DENIED",
                actor.model_dump(),
                {"role": actor.role},
            )
            raise HTTPException(
                403,
                detail={"code": "AUTHORITY_DENIED", "message": "Role cannot approve schedule changes"},
            )
        rec_obj = proposal.get("recovery") or {}
        selected_sup = rec_obj.get("selected_supplier") or {}
        selected_sups = rec_obj.get("selected_suppliers") or ([selected_sup] if selected_sup else [])
        snap_currency = (
            (proposal.get("baseline_snapshot") or {}).get("currency")
            or rec_obj.get("currency")
            or ("INR" if "freight_inr" in selected_sup else "USD")
        )
        identity_adapter = active_identity_adapter_label()
        if snap_currency == "INR":
            if len(selected_sups) > 1:
                freight_amount = sum(float(s.get("freight_inr", s.get("freight", 0.0))) for s in selected_sups)
            else:
                freight_amount = float(selected_sup.get("freight_inr", selected_sup.get("freight", 0.0)))
            authority_limit = ROLE_FREIGHT_LIMITS_INR[actor.role]
            if body.decision == "APPROVE" and freight_amount > authority_limit:
                store.add_audit(
                    actor.tenant_id,
                    proposal_id,
                    "SPENDING_LIMIT_EXCEEDED",
                    actor.model_dump(),
                    {"currency": "INR", "freight_inr": freight_amount, "limit_inr": authority_limit},
                )
                raise HTTPException(
                    403,
                    detail={
                        "code": "SPENDING_LIMIT_EXCEEDED",
                        "message": f"Supplier freight ₹{freight_amount:.2f} exceeds {actor.role} limit ₹{authority_limit:.2f}",
                    },
                )
        else:
            if len(selected_sups) > 1:
                freight_amount = sum(float(s.get("freight", 0.0)) for s in selected_sups)
            else:
                freight_amount = float(selected_sup.get("freight", 0.0))
            authority_limit = ROLE_FREIGHT_LIMITS[actor.role]
            if body.decision == "APPROVE" and freight_amount > authority_limit:
                store.add_audit(
                    actor.tenant_id,
                    proposal_id,
                    "SPENDING_LIMIT_EXCEEDED",
                    actor.model_dump(),
                    {"currency": "USD", "freight_usd": freight_amount, "limit_usd": authority_limit},
                )
                raise HTTPException(
                    403,
                    detail={
                        "code": "SPENDING_LIMIT_EXCEEDED",
                        "message": f"Supplier freight ${freight_amount:.2f} exceeds {actor.role} limit ${authority_limit:.2f}",
                    },
                )

        approval_ts = datetime.now(timezone.utc).isoformat()
        if body.decision == "REJECT":
            proposal["status"] = "REJECTED"
            proposal["approval"] = {
                "actor": actor.model_dump(),
                "identity_adapter": identity_adapter,
                "decision": "REJECT",
                "reason": body.reason,
                "timestamp": approval_ts,
                "authority_limit": authority_limit,
                "authority_currency": snap_currency,
                "proposal_hash": proposal["read_set"]["snapshot_hash"],
            }
            reject_resp = {
                "status": "REJECTED",
                "proposal_id": proposal_id,
                "duplicate": False,
                "identity_adapter": identity_adapter,
            }
            rej_res = store.reject_proposal(
                proposal, actor.model_dump(), reject_resp, idempotency_key=idem_key
            )
            if rej_res.get("idempotency_conflict"):
                store.add_audit(
                    actor.tenant_id,
                    proposal_id,
                    "IDEMPOTENCY_CONFLICT_REJECTED",
                    actor.model_dump(),
                    {"idempotency_key": idem_key, "prior_proposal_id": rej_res.get("prior_proposal_id")},
                )
                raise HTTPException(
                    409,
                    detail={
                        "code": "IDEMPOTENCY_CONFLICT",
                        "message": "Idempotency key already used for a different proposal or decision",
                    },
                )
            if rej_res.get("already_finalized"):
                raise HTTPException(
                    409,
                    detail={
                        "code": "INVALID_PROPOSAL_STATE",
                        "message": f"Proposal is {rej_res.get('current_status')}",
                    },
                )
            if rej_res.get("duplicate"):
                return {**rej_res, "identity_adapter": identity_adapter}
            return reject_resp

        proposal["approval"] = {
            "actor": actor.model_dump(),
            "identity_adapter": identity_adapter,
            "decision": "APPROVE",
            "reason": body.reason,
            "timestamp": approval_ts,
            "authority_limit": authority_limit,
            "authority_currency": snap_currency,
            "proposal_hash": proposal["read_set"]["snapshot_hash"],
        }

        # Step 4 (REVALIDATE) + Step 5 (COMMIT): atomic read-set OCC check + state/audit/outbox commit.
        result = store.commit(
            {**proposal, "status": "APPROVED"},
            actor.model_dump(),
            body.reason,
            idempotency_key=idem_key,
        )
        if result.get("idempotency_conflict"):
            store.add_audit(
                actor.tenant_id,
                proposal_id,
                "IDEMPOTENCY_CONFLICT_REJECTED",
                actor.model_dump(),
                {"idempotency_key": idem_key, "prior_proposal_id": result.get("prior_proposal_id")},
            )
            raise HTTPException(
                409,
                detail={
                    "code": "IDEMPOTENCY_CONFLICT",
                    "message": "Idempotency key already used for a different proposal or decision",
                },
            )
        if result.get("already_finalized"):
            raise HTTPException(
                409,
                detail={
                    "code": "INVALID_PROPOSAL_STATE",
                    "message": f"Proposal is {result.get('current_status')}",
                },
            )
        if result.get("duplicate"):
            return {**result, "identity_adapter": identity_adapter}
        if not result["committed"]:
            raise HTTPException(
                409,
                detail={
                    "code": "STALE_READ_SET",
                    "occ_code": result.get("occ_code", "OCC_VERSION_MISMATCH"),
                    "message": "State changed since proposal generation; no business-state or outbox effects created",
                    "expected_version": result["expected_version"],
                    "actual_version": result["actual_version"],
                    "entity_mismatches": result.get("entity_mismatches", []),
                    "rejection_audit_event_id": result.get("rejection_audit_event_id"),
                },
            )

        # Step 6/7 (REPLAY-ready response).
        return {
            "status": "COMMITTED",
            "proposal_id": proposal_id,
            "duplicate": False,
            "identity_adapter": identity_adapter,
            **result,
            "verification": verification.model_dump(mode="json") if verification else None,
        }

    @app.get("/api/v1/scenarios")
    def list_scenarios(actor: Actor = Depends(actor_context)):
        return store.list_scenarios(actor.tenant_id)

    @app.get("/api/v1/baselines/compare")
    def compare_baselines(actor: Actor = Depends(actor_context)):
        state, baseline_state, committed = store.get_consistent_snapshots(actor.tenant_id)
        eval_snapshot = (committed.get("baseline_snapshot") or baseline_state) if committed else state
        return run_baseline_comparison(eval_snapshot, baseline_state=baseline_state)

    @app.get(
        "/api/v1/audit/verify-chain",
        response_model=AuditVerifyChainResponse,
        responses={401: {"model": ApiError}, 403: {"model": ApiError}},
    )
    def verify_audit_chain(actor: Actor = Depends(actor_context)):
        return store.verify_audit_chain(actor.tenant_id)

    @app.post("/api/v1/outbox/reconcile")
    def reconcile_outbox(actor: Actor = Depends(actor_context)):
        _require_privileged_role(actor)
        return store.reconcile_uncertain_outbox(actor.tenant_id, actor.model_dump())

    @app.get(
        "/api/v1/blast-radius",
        response_model=BlastRadiusResponse,
        responses={401: {"model": ApiError}, 403: {"model": ApiError}},
    )
    def blast_radius(actor: Actor = Depends(actor_context)):
        state = store.get_state(actor.tenant_id)
        return build_blast_radius_graph(state)

    @app.get("/api/v1/replay/{scenario_id}")
    def replay(scenario_id: str, actor: Actor = Depends(actor_context)):
        if scenario_id not in KNOWN_SCENARIOS:
            raise HTTPException(404, detail={"code": "SCENARIO_NOT_FOUND", "message": "Unknown synthetic scenario"})
        trace = store.replay(actor.tenant_id, scenario_id)
        snapshot_bundle = trace.pop("_snapshot_bundle", None)
        active_id = trace["state"].get("scenario_id", SCENARIO_ID)
        if scenario_id != active_id:
            raise HTTPException(
                409,
                detail={
                    "code": "SCENARIO_MISMATCH",
                    "message": f"Active scenario is {active_id}; reset demo to {scenario_id} before replaying",
                },
            )
        trace["ledger"] = _reconcile_current_ledger(
            store, actor.tenant_id, snapshot_bundle=snapshot_bundle, preview_cache=preview_cache
        )
        return trace

    @app.get("/api/v1/disruptions/trend")
    def disruption_trend(actor: Actor = Depends(actor_context)):
        state = store.get_state(actor.tenant_id)
        scen_id = state.get("scenario_id", SCENARIO_ID)
        disr = state.get("disruptions", [])
        blocked_today = sum(
            1
            for r in evaluate_all(state)
            if r.get("readiness") in {"BLOCKED", "AT_RISK", "UNKNOWN"}
        )
        prior_days = _synthetic_6day_history(scen_id)
        today = {
            "date": "2026-11-25" if scen_id == "BLR-HERO-01" else "2026-11-18",
            "label": "Today",
            "parts_delay": sum(1 for d in disr if d.get("type") == "PARTS_DELAY"),
            "tech_absence": sum(1 for d in disr if d.get("type") == "TECH_ABSENCE"),
            "bay_outage": sum(1 for d in disr if d.get("type") == "BAY_OUTAGE"),
            "blocked_ro_count": blocked_today,
            "source": "active_scenario",
        }
        return {"scenario_id": scen_id, "days": [*prior_days, today]}

    @app.get(
        "/api/v1/metrics",
        response_model=MetricsResponse,
        responses={401: {"model": ApiError}, 403: {"model": ApiError}},
    )
    def metrics(actor: Actor = Depends(actor_context)):
        snapshot_bundle = store.get_consistent_snapshots(actor.tenant_id)
        state = snapshot_bundle[0]
        ledger, preview_rec = _reconcile_current_ledger_with_preview(
            store, actor.tenant_id, snapshot_bundle=snapshot_bundle, preview_cache=preview_cache
        )
        currency = ledger.get("currency") or scenario_currency(state)
        base = ledger["baseline"]
        rec = ledger["recovered"]
        delta = ledger["delta"]
        active_bays = len([b for b in state.get("bays", []) if b.get("online", True)])
        sup = preview_rec.get("selected_supplier") if preview_rec else None
        recommended_plan = (
            {
                "status": preview_rec.get("status", "FEASIBLE"),
                "engine": preview_rec.get("engine", "CP_SAT"),
                "solver_status": preview_rec.get("solver_status", "OPTIMAL"),
                "termination_reason": preview_rec.get("termination_reason"),
                "fallback_reason": preview_rec.get("fallback_reason"),
                "solver_runtime_ms": preview_rec.get("solver_runtime_ms"),
                "supplier_id": sup.get("supplier_id") if sup else None,
                "supplier_name": sup.get("supplier_name") if sup else None,
                "eta_p10": sup.get("eta_p10") if sup else None,
                "eta_p50": sup.get("eta_p50") if sup else None,
                "eta_p90": sup.get("eta_p90") if sup else None,
                "freight_cost": (
                    sup.get("freight_inr", sup.get("freight", 0.0))
                    if currency == "INR"
                    else sup.get("freight", 0.0)
                )
                if sup
                else 0.0,
                "currency": currency,
                "actions": preview_rec.get("actions", []),
            }
            if preview_rec
            else None
        )
        if currency == "INR":
            return {
                "scenario_id": state.get("scenario_id", "BLR-HERO-01"),
                "evidence": state.get("evidence_label", "SYNTHETIC — NOT OBSERVED DEALER PERFORMANCE"),
                "currency": "INR",
                "currency_code": "INR",
                "original_promise_min": rec["critical_promise_min"],
                "original_promise_tick": rec["critical_promise_tick"],
                "baseline_completion_min": base["critical_completion_min"],
                "baseline_completion_tick": base["critical_completion_tick"],
                "recovered_completion_min": rec["critical_completion_min"],
                "recovered_completion_tick": rec["critical_completion_tick"],
                "completion_earlier_min": delta["completion_earlier_min"],
                "completion_earlier_ticks": delta["completion_earlier_ticks"],
                "minutes_early_vs_promise": rec["minutes_early_vs_promise"],
                "heavy_bay_blocked_before_min": base["heavy_bay_blocked_min"],
                "heavy_bay_blocked_after_min": rec["heavy_bay_blocked_min"],
                "heavy_bay_blocked_avoided_min": delta["heavy_bay_blocked_avoided_min"],
                "hotshot_freight_inr": rec["freight_inr"],
                "baseline_gross_inr": base["gross_inr"],
                "baseline_lateness_inr": base["lateness_inr"],
                "baseline_objective_inr": base["net_objective_inr"],
                "recovered_gross_inr": rec["gross_inr"],
                "recovered_lateness_inr": rec["lateness_inr"],
                "recovered_objective_inr": rec["net_objective_inr"],
                "objective_delta_inr": delta["net_objective_delta_inr"],
                "active_ro_count": rec["total_orders"],
                "active_bay_count": active_bays,
                "on_time_promise_pct_before": base["on_time_promise_pct"],
                "on_time_promise_pct_after": rec["on_time_promise_pct"],
                "bay_utilization_pct_before": base["bay_utilization_pct"],
                "bay_utilization_pct_after": rec["bay_utilization_pct"],
                "state_version": state["state_version"],
                "objective_components": objective_components_summary(ledger),
                "ledger": ledger,
                "recommended_plan": recommended_plan,
            }

        india_model = compute_india_rooftop_model()
        return {
            "scenario_id": state.get("scenario_id", SCENARIO_ID),
            "evidence": "SYNTHETIC — NOT OBSERVED DEALER PERFORMANCE",
            "currency": "USD objective only",
            "currency_code": "USD",
            "original_promise_min": rec["critical_promise_min"],
            "original_promise_tick": rec["critical_promise_tick"],
            "baseline_completion_min": base["critical_completion_min"],
            "baseline_completion_tick": base["critical_completion_tick"],
            "recovered_completion_min": rec["critical_completion_min"],
            "recovered_completion_tick": rec["critical_completion_tick"],
            "completion_earlier_min": delta["completion_earlier_min"],
            "completion_earlier_ticks": delta["completion_earlier_ticks"],
            "minutes_early_vs_promise": rec["minutes_early_vs_promise"],
            "heavy_bay_blocked_before_min": base["heavy_bay_blocked_min"],
            "heavy_bay_blocked_after_min": rec["heavy_bay_blocked_min"],
            "heavy_bay_blocked_avoided_min": delta["heavy_bay_blocked_avoided_min"],
            "hotshot_freight_usd": rec["freight_usd"],
            "baseline_gross_usd": base["gross_usd"],
            "baseline_lateness_usd": base["lateness_usd"],
            "baseline_objective_usd": base["net_objective_usd"],
            "recovered_gross_usd": rec["gross_usd"],
            "recovered_lateness_usd": rec["lateness_usd"],
            "recovered_objective_usd": rec["net_objective_usd"],
            "objective_delta_usd": delta["net_objective_delta_usd"],
            "active_ro_count": rec["total_orders"],
            "active_bay_count": active_bays,
            "on_time_promise_pct_before": base["on_time_promise_pct"],
            "on_time_promise_pct_after": rec["on_time_promise_pct"],
            "bay_utilization_pct_before": base["bay_utilization_pct"],
            "bay_utilization_pct_after": rec["bay_utilization_pct"],
            "state_version": state["state_version"],
            "annual_rooftop_value_inr": india_model["annual_rooftop_value_inr"],
            "annual_recovery_only_inr": india_model["annual_recovery_only_inr"],
            "financial_model_label": india_model["financial_model_label"],
            "objective_components": objective_components_summary(ledger),
            "ledger": ledger,
            "india_model": india_model,
            "recommended_plan": recommended_plan,
        }

    @app.post(
        "/api/v1/agent-arena/run",
        response_model=AgentArenaResponse,
        responses={401: {"model": ApiError}, 403: {"model": ApiError}, 422: {"model": ApiError}},
    )
    def agent_arena(actor: Actor = Depends(actor_context)):
        _require_privileged_role(actor)
        try:
            return run_agent_arena(store, actor.model_dump(), actor.tenant_id, actor.rooftop_id)
        except ValueError as exc:
            raise HTTPException(422, detail={"code": "ARENA_SETUP_FAILED", "message": str(exc)}) from exc

    @app.get("/api/v1/customer/vehicles")
    def customer_vehicles(actor: Actor = Depends(actor_context)):
        state = store.get_state(actor.tenant_id)
        return list_customer_vehicles(state)

    @app.get(
        "/api/v1/customer/tracker/{vehicle_token}",
        response_model=CustomerTrackerResponse,
        responses={401: {"model": ApiError}, 403: {"model": ApiError}, 404: {"model": ApiError}},
    )
    def customer_tracker(vehicle_token: str, actor: Actor = Depends(actor_context)):
        inputs = store.get_customer_projection_inputs(actor.tenant_id)
        try:
            return build_customer_tracker(inputs, vehicle_token)
        except KeyError as exc:
            raise HTTPException(
                404,
                detail={"code": "VEHICLE_TOKEN_NOT_FOUND", "message": str(exc)},
            ) from exc

    @app.get("/api/v1/intake/samples")
    def intake_samples(actor: Actor = Depends(actor_context)):
        dataset = load_intake_dataset()
        held_out = evaluate_intake_dataset()
        return {
            "dataset_id": dataset.get("dataset_id"),
            "synthetic": True,
            "evidence_label": dataset.get("evidence_label", "SYNTHETIC DATA — DEMONSTRATION ONLY"),
            "samples": dataset.get("messages", []),
            "held_out_evaluation": held_out,
        }

    @app.post(
        "/api/v1/intake/extract",
        response_model=IntakeExtractResponse,
        responses={401: {"model": ApiError}, 403: {"model": ApiError}},
    )
    def intake_extract(body: IntakeExtractRequest, actor: Actor = Depends(actor_context)):
        state = store.get_state(actor.tenant_id)
        return extract_supplier_event(body.raw_text, state)

    @app.post(
        "/api/v1/intake/confirm",
        response_model=IntakeConfirmResponse,
        responses={401: {"model": ApiError}, 403: {"model": ApiError}, 409: {"model": ApiError}, 422: {"model": ApiError}},
    )
    def intake_confirm(body: IntakeConfirmRequest, actor: Actor = Depends(actor_context)):
        _require_privileged_role(actor)
        state = store.get_state(actor.tenant_id)
        extracted = extract_supplier_event(body.raw_text, state)
        ext_cand = extracted.get("candidate_event")
        if extracted["status"] == "ABSTAINED" or not ext_cand:
            raise HTTPException(
                422,
                detail={
                    "code": "INTAKE_CONFIRMATION_REJECTED",
                    "reason": extracted.get("abstention_reason"),
                    "message": extracted.get("abstention_detail") or "Abstained intake cannot be confirmed.",
                },
            )
        cand = dict(body.candidate_event or {})
        event_type = str(cand.get("event_type") or "SUPPLIER_ETA_UPDATE")
        part_id = cand.get("part_id")
        ro_id = cand.get("ro_id")
        rev_eta = cand.get("revised_eta_min")
        qty = int(cand.get("quantity") or 0)
        known_ros = {o["id"] for o in state.get("repair_orders", [])}
        if (
            event_type != "SUPPLIER_ETA_UPDATE"
            or not part_id
            or part_id != ext_cand.get("part_id")
            or part_id not in state.get("parts", {})
            or (ro_id is not None and ro_id not in known_ros)
            or rev_eta is None
            or int(rev_eta) < 1
            or int(rev_eta) > 2880
            or qty <= 0
            or qty > 20
        ):
            raise HTTPException(
                422,
                detail={
                    "code": "INTAKE_CONFIRMATION_REJECTED",
                    "message": "Candidate event fields failed rooftop state or extraction binding validation.",
                },
            )

        bound_cand = {
            "event_type": "SUPPLIER_ETA_UPDATE",
            "part_id": str(part_id),
            "ro_id": str(ro_id) if ro_id is not None else None,
            "revised_eta_min": int(rev_eta),
            "delay_minutes": max(0, int(cand.get("delay_minutes") or ext_cand.get("delay_minutes") or 0)),
            "quantity": qty,
            "source_reference": str(cand.get("source_reference") or ext_cand.get("source_reference") or "supplier-intake-paste")[:128],
            "timezone": str(ext_cand.get("timezone") or "IST (UTC+05:30)"),
            "fitment_verified": bool(ext_cand.get("fitment_verified", True)),
        }
        ingest_payload = {
            "event_type": "SUPPLIER_ETA_UPDATE",
            "target": str(bound_cand["ro_id"] or part_id),
            "source": f"intake:{extracted['extractor_mode']}",
            "idempotency_key": body.idempotency_key,
            "payload": {
                **bound_cand,
                "content_hash": extracted["content_hash"],
                "extractor_mode": extracted["extractor_mode"],
                "model_version": extracted["model_version"],
                "human_edits": body.human_edits,
            },
        }
        try:
            ingested = store.ingest_event(
                actor.tenant_id,
                ingest_payload,
                extra_audit={
                    "event_type": "INTAKE_CONFIRMED",
                    "actor": actor.model_dump(),
                    "payload": {
                        "part_id": bound_cand["part_id"],
                        "ro_id": bound_cand["ro_id"],
                        "revised_eta_min": bound_cand["revised_eta_min"],
                        "quantity": qty,
                        "content_hash": extracted["content_hash"],
                        "extractor_mode": extracted["extractor_mode"],
                        "model_version": extracted["model_version"],
                        "human_edits": body.human_edits,
                    },
                },
            )
        except ValueError as exc:
            if str(exc) == "IDEMPOTENCY_CONFLICT":
                raise HTTPException(
                    409,
                    detail={
                        "code": "IDEMPOTENCY_CONFLICT",
                        "message": "Idempotency key already used for a different intake event payload",
                    },
                ) from exc
            raise
        return {
            **ingested,
            "extractor_mode": extracted["extractor_mode"],
            "model_version": extracted["model_version"],
            "content_hash": extracted["content_hash"],
        }

    @app.get("/api/v1/explain/latest")
    def explain_latest(actor: Actor = Depends(actor_context)):
        state = store.get_state(actor.tenant_id)
        proposal = store.get_latest_proposal(actor.tenant_id)
        return explain_proposal(proposal, state)

    @app.get(
        "/api/v1/benchmark/report",
        response_model=BenchmarkReportResponse,
        responses={404: {"model": ApiError}},
    )
    def benchmark_report():
        report_path = Path(__file__).resolve().parents[2] / "data" / "benchmark_results.json"
        if not report_path.exists():
            raise HTTPException(
                404,
                detail={
                    "code": "BENCHMARK_REPORT_NOT_FOUND",
                    "message": "Run python scripts/run_benchmark.py to generate persisted 90-seed results.",
                },
            )
        import json

        return json.loads(report_path.read_text(encoding="utf-8"))

    @app.get("/api/v1/datagen/distributions")
    def datagen_distributions():
        return build_datagen_distributions()

    @app.post("/api/v1/impact/calculate")
    def impact_calculate(body: ImpactCalculateRequest):
        return calculate_impact(
            preset=body.preset,
            ro_per_year=body.ro_per_year,
            stall_rate=body.stall_rate,
            working_days_per_year=body.working_days_per_year,
            bay_hour_contribution_inr=body.bay_hour_contribution_inr,
            handling_cost_per_stall_inr=body.handling_cost_per_stall_inr,
            paid_work_backfill_pct=body.paid_work_backfill_pct,
            enable_secondary_levers=body.enable_secondary_levers,
            recurring_software_cost_inr=body.recurring_software_cost_inr,
            one_time_setup_cost_inr=body.one_time_setup_cost_inr,
        )

    @app.post("/api/v1/demo/reset")
    def reset_demo(scenario_id: str = SCENARIO_ID, actor: Actor = Depends(actor_context)):
        _require_privileged_role(actor)
        if scenario_id not in KNOWN_SCENARIOS:
            raise HTTPException(404, detail={"code": "SCENARIO_NOT_FOUND", "message": f"Unknown scenario {scenario_id!r}"})
        preview_cache.clear()
        state = store.reset_demo(actor.tenant_id, scenario_id)
        return {
            "status": "RESET",
            "scenario_id": state.get("scenario_id", scenario_id),
            "currency": scenario_currency(state),
            "state_version": state["state_version"],
            "state": {**state, "readiness": evaluate_all(state)},
        }

    return app


app = create_app()
