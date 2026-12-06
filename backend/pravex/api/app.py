"""Thin FastAPI application: authenticated routes over the Promise Kernel and services.

Golden path: load scenario (dev) -> blast radius -> run recovery (agent proposes, kernel verifies)
-> approve & commit (manager) -> outbox drains to the shadow DMS sink -> replay / audit / value.
"""

from __future__ import annotations

import os
import re
import time
import uuid
from datetime import UTC
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from pravex.api.schemas import (
    ApproveRequest,
    CabinBookRequest,
    CabinReportRequest,
    CabinSessionRequest,
    CompleteRoRequest,
    ExplainRequest,
    HubFixtureRequest,
    ImportRequest,
    IntakeConfirmRequest,
    IntakeRequest,
    LoadScenarioRequest,
    NetworkMembershipRequest,
    PromiseQuoteRequest,
    QuoteCalibrationRequest,
    RecordPnLRequest,
    RecoveryJobRequest,
    RecoveryRequest,
    WhatIfRequest,
)
from pravex.config import Settings, get_settings
from pravex.domain.errors import EntityNotFoundError, PolicyDeniedError, PravexError
from pravex.domain.events import DisruptionEvent
from pravex.domain.models import AutonomyLevel, OperationState, Principal, Role
from pravex.domain.proposals import ApprovalInput, Proposal
from pravex.impact.pnl import EventPnLStatement, benchmark_cross_store, compute_event_pnl, detect_parts_anomalies
from pravex.kernel.audit import verify_audit_chain
from pravex.kernel.commit import PromiseKernel
from pravex.planning.baselines import baseline_plans
from pravex.planning.economics import EconomicWeights
from pravex.planning.heuristic import plan_heuristic
from pravex.planning.readiness import classify_readiness
from pravex.policy.rules import PolicyEngine
from pravex.services.recovery import NothingToProtect, blast_radius, business_case, recovery_payload, run_recovery, value_summary
from pravex.state.db import Database
from pravex.state.read import ReadRepository

VERSION = "1.0.0"
QUEUE_BUDGET_S = 2.0  # planning budget while other recoveries wait for a planner slot (halved for longer queues)
PLANNER_NICE = 10  # planner threads run below the request threads, so screen reads stay fast under load


def create_app(settings: Settings | None = None) -> Any:
    from fastapi.middleware.cors import CORSMiddleware
    from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram, generate_latest

    from pravex.api.auth import verify_jwt_token

    cfg = settings or get_settings()
    cfg.assert_safe_for_environment()
    db = Database(cfg.database_url)
    read_repo = ReadRepository(db)
    kernel = PromiseKernel(db=db, read_repo=read_repo, policy=PolicyEngine(autonomy_level=AutonomyLevel(cfg.autonomy_level)))
    weights = EconomicWeights(
        gross_per_bay_hour_usd=cfg.gross_per_bay_hour_usd,
        overnight_cost_usd=cfg.overnight_cost_usd,
    )

    registry = CollectorRegistry()
    m_commits = Counter("pravex_commit_total", "Kernel commit outcomes", ["status"], registry=registry)
    m_proposals = Counter("pravex_proposal_total", "Proposals verified", ["ok"], registry=registry)
    m_recovery = Histogram("pravex_recovery_seconds", "Recovery run latency", registry=registry, buckets=(0.1, 0.5, 1, 2, 3.5, 5, 8, 13))
    m_requests = Histogram("pravex_http_seconds", "HTTP latency", ["route"], registry=registry)

    app = FastAPI(title="PRAVEX API", version=VERSION)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def _timing(request: Request, call_next: Any) -> Any:
        t0 = time.perf_counter()
        response = await call_next(request)
        route = request.scope.get("route")
        m_requests.labels(getattr(route, "path", "unmatched")).observe(time.perf_counter() - t0)
        return response

    @app.exception_handler(PravexError)
    async def pravex_error_handler(_request: Request, exc: PravexError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.http_status, content={"code": exc.code, "message": exc.message, "details": exc.details, "correlation_id": str(uuid.uuid4())}
        )

    def current_principal(
        request: Request,
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
        x_role: str | None = Header(default=None, alias="X-Role"),
    ) -> Principal:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Missing Bearer JWT token.")
        principal = verify_jwt_token(
            authorization[7:].strip(),
            secret=cfg.jwt_secret,
            issuer=cfg.jwt_issuer,
            audience=cfg.jwt_audience,
            header_tenant_id=x_tenant_id,
            header_role=x_role,
            algorithm=cfg.jwt_algorithm,
            jwks_url=cfg.jwt_jwks_url,
        )
        if principal.role == Role.CUSTOMER and not request.url.path.startswith("/api/v1/cabin/"):
            raise PolicyDeniedError("Customer tokens may only use the Cabin API.")
        return principal

    def require(*roles: Role) -> Any:
        def _dep(actor: Principal = Depends(current_principal)) -> Principal:
            if actor.role not in roles:
                raise PolicyDeniedError(f"Role '{actor.role.value}' may not call this route.")
            return actor

        return _dep

    managers = require(Role.SERVICE_MANAGER, Role.ADMIN)

    # ------------------------------------------------------------ health
    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "version": VERSION}

    @app.get("/readyz")
    def readyz() -> JSONResponse:
        try:
            from ortools.sat.python import cp_model  # noqa: F401

            solver_ok = True
        except ImportError:
            solver_ok = False
        db_ok = db.ping()
        ok = db_ok and solver_ok
        return JSONResponse(status_code=200 if ok else 503, content={"ready": ok, "database": db_ok, "solver": solver_ok, "version": VERSION})

    @app.get("/metrics")
    def metrics() -> Response:
        return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)

    # ------------------------------------------------------------ state & events
    @app.get("/api/v1/state")
    def get_state(actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
        return {"snapshot": snap.model_dump(mode="json"), "snapshot_hash": snap.snapshot_hash(), "entity_versions": snap.entity_versions()}

    @app.post("/api/v1/readiness/evaluate")
    def evaluate_readiness(actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
        return {"state_version": snap.state_version, "assessments": [classify_readiness(ro, snap).__dict__ for ro in snap.repair_orders]}

    @app.post("/api/v1/events")
    def ingest_event(event: DisruptionEvent, actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        return {"ingested": kernel.ingest_event(event, actor), "event_id": event.event_id}

    @app.get("/api/v1/blast-radius")
    def get_blast_radius(actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        return blast_radius(read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id))

    # ------------------------------------------------------------ proposals & recovery
    @app.post("/api/v1/proposals")
    def submit_proposal(proposal: Proposal, actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        stored, report = kernel.submit_proposal(proposal, actor)
        m_proposals.labels(str(report.ok).lower()).inc()
        return {"proposal": stored.model_dump(mode="json"), "proposal_hash": stored.proposal_hash(), "verification": report.model_dump(mode="json")}

    import threading

    _slots = threading.BoundedSemaphore(cfg.planner_slots)

    _queue = {"waiting": 0}
    _qlock = threading.Lock()

    class _PlannerSlot:
        """Bounded planner concurrency: wait up to 45 s for a slot, then 503 + Retry-After instead of hanging.

        ``budget_s`` is the load-aware planning budget for whoever holds the slot: the full budget when nobody
        else is waiting, a short one when recoveries are queued behind it, so the queue drains and every
        manager gets a verified plan quickly (recovery p95 under busy load)."""

        def __init__(self) -> None:
            self.local = threading.local()

        def __enter__(self) -> _PlannerSlot:
            with _qlock:
                _queue["waiting"] += 1
            try:
                ok = _slots.acquire(timeout=45.0)
            finally:
                with _qlock:
                    _queue["waiting"] -= 1
            if not ok:
                raise HTTPException(status_code=503, detail="All planners are busy. Try again in a few seconds.", headers={"Retry-After": "5"})
            return self

        def __exit__(self, *exc: object) -> None:
            _slots.release()

        def budget_s(self, requested: float | None) -> float | None:
            queued = _queue["waiting"]
            if queued == 0:
                return requested
            short = QUEUE_BUDGET_S if queued <= 2 else QUEUE_BUDGET_S / 2
            return min(requested, short) if requested is not None else short

    planner_slots = _PlannerSlot()

    def _lower_priority() -> None:
        # planner threads (and the CP-SAT threads they start, which inherit it) run at a lower CPU priority,
        # so screen reads stay fast while recoveries saturate the cores (measured in the stress test)
        try:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), PLANNER_NICE)
        except (AttributeError, OSError):
            pass  # not available on this platform: plain priority

    from concurrent.futures import ThreadPoolExecutor

    planner_pool = ThreadPoolExecutor(max_workers=cfg.planner_slots, thread_name_prefix="planner", initializer=_lower_priority)

    def on_planner(fn: Any, *args: Any, **kwargs: Any) -> Any:
        return planner_pool.submit(fn, *args, **kwargs).result()

    @app.post("/api/v1/recovery/run")
    def recovery_run(body: RecoveryRequest | None = None, actor: Principal = Depends(managers)) -> dict[str, Any]:
        req = body or RecoveryRequest()
        t0 = time.perf_counter()
        with planner_slots as slot:  # queue behind other planner runs; read the state only once it is our turn
            snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
            out = on_planner(
                run_recovery, kernel, snap, actor, weights=weights, budget_s=slot.budget_s(req.budget_s), source_event_ids=tuple(req.source_event_ids)
            )
        m_recovery.observe(time.perf_counter() - t0)
        if out.verification is not None:
            m_proposals.labels(str(out.verification.ok).lower()).inc()
        return recovery_payload(out)

    # ------------------------------------------------------------ planner job queue (asynchronous recovery)
    @app.post("/api/v1/recovery/jobs", status_code=202)
    def enqueue_recovery(body: RecoveryJobRequest | None = None, actor: Principal = Depends(managers)) -> dict[str, Any]:
        """Queue a recovery (or protect) run for the planner workers and return at once. Workers claim jobs from
        the database with SKIP LOCKED, so the planner capacity is shared by every API replica and the web
        process never runs the optimiser. Poll ``GET /api/v1/recovery/jobs/{job_id}``."""
        req = body or RecoveryJobRequest()
        job_id = kernel.enqueue_planner_job(actor, req.mode, req.budget_s)
        return {"job_id": job_id, "status": "QUEUED", "poll": f"/api/v1/recovery/jobs/{job_id}"}

    @app.get("/api/v1/recovery/jobs/{job_id}")
    def recovery_job(job_id: str, actor: Principal = Depends(managers)) -> dict[str, Any]:
        if not re.fullmatch(r"PJ-[0-9a-f]{16}", job_id):
            raise EntityNotFoundError("Job not found in scope.")
        j = read_repo.get_planner_job(actor.tenant_id, actor.rooftop_id, job_id)
        if j is None:
            raise EntityNotFoundError("Job not found in scope.")
        j.pop("requested_by", None)
        return j

    @app.post("/api/v1/proposals/{proposal_id}/approve")
    def approve_and_commit(proposal_id: uuid.UUID, body: ApproveRequest, actor: Principal = Depends(managers)) -> JSONResponse:
        """The approval identity is the authenticated principal; nothing in the body can change it."""
        row = read_repo.get_proposal_row(actor.tenant_id, actor.rooftop_id, str(proposal_id))
        if row is None:
            raise EntityNotFoundError(f"Proposal {proposal_id} not found in scope.")
        from datetime import datetime

        approval = ApprovalInput(
            actor_id=actor.sub, actor_role=actor.role.value, reason=body.reason, proposal_hash=row["proposal_hash"], approved_at=datetime.now(UTC)
        )
        result = kernel.commit(proposal_id, approval, actor)
        m_commits.labels(result.status.value).inc()
        return JSONResponse(status_code=result.http_status, content=result.model_dump(mode="json"))

    @app.post("/api/v1/proposals/{proposal_id}/commit")
    def commit_proposal(proposal_id: uuid.UUID, approval: ApprovalInput | None = None, actor: Principal = Depends(current_principal)) -> JSONResponse:
        result = kernel.commit(proposal_id, approval, actor)
        m_commits.labels(result.status.value).inc()
        return JSONResponse(status_code=result.http_status, content=result.model_dump(mode="json"))

    @app.get("/api/v1/replay/{proposal_id}")
    def replay(proposal_id: uuid.UUID, actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        pid = str(proposal_id)
        row = read_repo.get_proposal_row(actor.tenant_id, actor.rooftop_id, pid)
        if row is None:
            raise EntityNotFoundError(f"Proposal {proposal_id} not found in scope.")
        audit = [a for a in read_repo.list_audit_rows(actor.tenant_id, actor.rooftop_id) if pid in str(a["payload"])]
        outbox = [o for o in read_repo.list_outbox_rows(actor.tenant_id, actor.rooftop_id) if str(o["proposal_id"]) == pid]
        return {
            "proposal": {
                k: row[k]
                for k in ("proposal_id", "proposer_id", "status", "proposal_hash", "actions", "read_set", "verification", "commit_result", "expires_at")
            },
            "approvals": read_repo.list_approvals(actor.tenant_id, actor.rooftop_id, pid),
            "recovery_runs": read_repo.list_recovery_runs(actor.tenant_id, actor.rooftop_id, pid),
            "audit": [{"seq": a["seq"], "kind": a["kind"], "at": a["at"], "row_hash": a["row_hash"]} for a in audit],
            "outbox": [{"outbox_id": o["outbox_id"], "action_type": o["action_type"], "status": o["status"], "attempts": o["attempts"]} for o in outbox],
        }

    # ------------------------------------------------------------ outbox & audit
    @app.get("/api/v1/outbox")
    def outbox(actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        rows = read_repo.list_outbox_rows(actor.tenant_id, actor.rooftop_id)
        counts: dict[str, int] = {}
        for r in rows:
            counts[str(r["status"])] = counts.get(str(r["status"]), 0) + 1
        return {
            "counts": counts,
            "rows": [
                {
                    "outbox_id": r["outbox_id"],
                    "proposal_id": r["proposal_id"],
                    "action_type": r["action_type"],
                    "status": r["status"],
                    "attempts": r["attempts"],
                }
                for r in rows[-200:]
            ],
        }

    @app.get("/api/v1/audit/verify")
    def audit_verify(actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        rows = read_repo.list_audit_rows(actor.tenant_id, actor.rooftop_id)
        ok, broken_seq = verify_audit_chain(rows)
        return {"ok": ok, "row_count": len(rows), "first_broken_seq": broken_seq}

    # ------------------------------------------------------------ value
    @app.get("/api/v1/value/summary")
    def get_value_summary(actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        runs = read_repo.list_recovery_runs(actor.tenant_id, actor.rooftop_id)
        return value_summary(runs, read_repo.proposal_statuses(actor.tenant_id, actor.rooftop_id))

    @app.get("/api/v1/value/business-case")
    def get_business_case(rooftops: int = 3000, ros_per_year: int = 16000, actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        if not (1 <= rooftops <= 100_000 and 100 <= ros_per_year <= 200_000):
            raise HTTPException(status_code=422, detail="rooftops or ros_per_year out of range")
        return business_case(rooftops=rooftops, ros_per_year=ros_per_year, gross_per_bay_hour_usd=weights.gross_per_bay_hour_usd)

    @app.get("/api/v1/impact/parts-anomalies")
    def parts_anomalies(actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
        return {"state_version": snap.state_version, "anomalies": [a.__dict__ for a in detect_parts_anomalies(snap)]}

    @app.post("/api/v1/impact/pnl")
    def record_impact_pnl(body: RecordPnLRequest, actor: Principal = Depends(managers)) -> dict[str, Any]:
        """Single-event P&L. Rates come from tenant configuration, never from the caller."""
        snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
        ok_w, wait_ops = plan_heuristic(snap, strategy="slack")
        ok_r, rec_ops = plan_heuristic(snap, strategy="slack", part_eta_override=body.part_eta_override)
        if not (ok_w and ok_r):
            raise HTTPException(status_code=422, detail="Unable to compute feasible recovery schedule for P&L.")
        try:
            stmt = compute_event_pnl(
                snap,
                unmitigated_ops=list(snap.operations),
                wait_for_stock_ops=wait_ops,
                recovered_ops=rec_ops,
                currency=body.currency,
                fx_rate_from_usd=body.fx_rate_from_usd,
                contribution_per_bay_hour_usd=weights.gross_per_bay_hour_usd,
                expedite_freight_usd=body.expedite_freight_usd,
                handling_friction_usd=body.handling_friction_usd,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        pnl_id = kernel.record_pnl_statement(actor, stmt.currency, stmt.__dict__)
        return {"pnl_id": pnl_id, "statement": stmt.__dict__}

    @app.get("/api/v1/impact/cross-store")
    def get_cross_store_benchmark(actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        rows = read_repo.list_pnl_statements(actor.tenant_id)
        stmts = [EventPnLStatement(**r["payload"]) for r in rows]
        return {"tenant_id": actor.tenant_id, "benchmark": benchmark_cross_store(stmts).__dict__}

    # ------------------------------------------------------------ AI intake (guarded)
    from pravex.agents.intake_hybrid import build_intake_service

    intake = build_intake_service(cfg)

    @app.post("/api/v1/intake/extract")
    def intake_extract(body: IntakeRequest, actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
        return intake.extract(body.text, snap).as_dict()

    @app.post("/api/v1/intake/confirm")
    def intake_confirm(body: IntakeConfirmRequest, actor: Principal = Depends(managers)) -> dict[str, Any]:
        """A manager confirms an AI-drafted supplier update. The server re-extracts the same text and
        refuses if the confirmed fields differ from its own draft, so a client cannot smuggle a value in."""
        import hashlib
        from datetime import datetime

        from pravex.domain.events import DisruptionType

        snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
        draft = intake.extract(body.text, snap)
        if not draft.accepted or draft.part_id != body.part_id or draft.revised_eta_min != body.revised_eta_min:
            raise HTTPException(status_code=409, detail="The confirmed fields do not match the intake draft for this message; nothing was applied.")
        eta_p50 = int(body.revised_eta_min)
        eta_p90 = eta_p50 + 30
        digest = hashlib.sha256(body.text.encode()).hexdigest()
        # event ids are global keys: scope them to the rooftop and the state version (the same supplier
        # message confirmed at two rooftops, or twice in one day, collided and returned a 500)
        scoped = hashlib.sha256(f"{actor.tenant_id}|{actor.rooftop_id}|{snap.state_version}|{digest}".encode()).hexdigest()
        event = DisruptionEvent(
            event_id=f"EVT-INTAKE-{scoped[:16]}",
            tenant_id=actor.tenant_id,
            rooftop_id=actor.rooftop_id,
            idempotency_key=f"intake-{digest[:32]}-{snap.state_version}",
            disruption_type=DisruptionType.PARTS_DELAY,
            target_id=body.part_id,
            delay_min=0,
            revised_eta_min=eta_p50,
            source="ai_intake_confirmed",
            observed_at=datetime.now(UTC),
        )
        version = kernel.apply_supplier_eta(actor, event, body.part_id, eta_p50, eta_p90)
        return {"applied": True, "event_id": event.event_id, "part_id": body.part_id, "eta_p50_min": eta_p50, "eta_p90_min": eta_p90, "state_version": version}

    @app.post("/api/v1/import/repair-orders")
    def import_repair_orders(body: ImportRequest, actor: Principal = Depends(managers)) -> dict[str, Any]:
        """Read a dealer's open-RO export (CSV, TSV, Excel or JSON, in whatever layout the DMS produced).
        `check` only reports what would be loaded; `load` writes the accepted orders through the kernel.
        Bad rows are set aside with a reason and never stop the rest of the file."""
        import base64
        import binascii

        from pravex.adapters.dealer_import import MAX_BYTES, parse_dealer_export

        try:
            data = base64.b64decode(body.content_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(status_code=422, detail="content_base64 is not valid base64.") from exc
        if len(data) > MAX_BYTES:
            raise HTTPException(status_code=413, detail=f"The file is larger than {MAX_BYTES // 1_000_000} MB; split it and import each part.")
        snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
        report = parse_dealer_export(
            data,
            body.filename,
            tenant_id=actor.tenant_id,
            hmac_key=cfg.hmac_key,
            known_skills={o.required_skill for o in snap.operations} | {s for t in snap.technicians for s in t.skills},
            close_min=snap.calendar.close_min,
            now_min=snap.now_min,
            existing_ro_ids={r.ro_id for r in snap.repair_orders},
        )
        out: dict[str, Any] = report.as_dict() | {"mode": body.mode, "loaded": False}
        if body.mode == "check" or not report.repair_orders:
            return out
        taken = {o.op_id for o in snap.operations} & {o.op_id for o in report.operations}
        if taken:
            raise HTTPException(status_code=409, detail=f"Job ids already in use at this rooftop: {', '.join(sorted(taken)[:5])}; nothing was loaded.")
        if len(snap.repair_orders) + len(report.repair_orders) > 2000 or len(snap.operations) + len(report.operations) > 5000:
            raise HTTPException(status_code=413, detail="Loading this file would exceed the rooftop's limit of 2,000 open repair orders or 5,000 jobs.")
        summary: dict[str, object] = dict(report.counts())
        out["state_version"] = kernel.import_repair_orders(
            actor, list(report.repair_orders), list(report.operations), source=body.filename[:120], summary=summary
        )
        out["loaded"] = True
        return out

    # ------------------------------------------------------------ Promise Confidence, ledger, arena
    from pravex.services.arena import run_arena
    from pravex.services.confidence import promise_confidence
    from pravex.services.ledger import build_ledger, business_model, invoice_preview

    @app.get("/api/v1/confidence")
    def get_confidence(actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        return promise_confidence(read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id))

    @app.post("/api/v1/confidence/protect")
    def protect_promises(actor: Principal = Depends(managers)) -> dict[str, Any]:
        """Early recovery: re-plan a still-valid day so at-risk promises get slack before they break."""
        with planner_slots:
            snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
            if blast_radius(snap)["summary"]["broken_jobs"]:
                raise HTTPException(status_code=409, detail="The plan is already broken by a disruption. Run a recovery first.")
            try:
                out = on_planner(run_recovery, kernel, snap, actor, weights=weights, mode="protect")
            except NothingToProtect as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
        prop = out.proposal
        return {
            "run_id": out.run_id,
            "proposal": None if prop is None else {"proposal_id": str(prop.proposal_id), "proposal_hash": prop.proposal_hash(), "status": prop.status.value},
            "verification": None if out.verification is None else out.verification.model_dump(mode="json"),
            "evidence": out.evidence(),
        }

    def _ledger(actor: Principal) -> dict[str, Any]:
        return build_ledger(
            read_repo.list_recovery_runs(actor.tenant_id, actor.rooftop_id),
            read_repo.proposal_statuses(actor.tenant_id, actor.rooftop_id),
            read_repo.list_audit_rows(actor.tenant_id, actor.rooftop_id),
        )

    @app.get("/api/v1/ledger")
    def get_ledger(actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        led = _ledger(actor)
        return led | {"invoice_preview": invoice_preview(led)}

    @app.get("/api/v1/value/business-model")
    def get_business_model(actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        return business_model()

    @app.post("/api/v1/arena/run")
    def arena_run(actor: Principal = Depends(managers)) -> dict[str, Any]:
        return run_arena(read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id), actor)

    # ------------------------------------------------------------ Manager Operations Hub read models
    from pravex.services import dashboard as dash

    def _snap_status(actor: Principal) -> tuple[Any, Any]:
        snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
        return snap, dash.ro_statuses(snap)

    def _latest_run(actor: Principal) -> dict[str, Any] | None:
        runs = read_repo.list_recovery_runs(actor.tenant_id, actor.rooftop_id)
        return runs[-1] if runs else None

    def _run_is_current(actor: Principal, run: dict[str, Any] | None, state_version: int) -> bool:
        """A run describes the current state if nothing changed since, or the only change is its own commit."""
        if run is None:
            return False
        if int(run["state_version"]) == state_version:
            return True
        if not run.get("proposal_id"):
            return False
        prop = read_repo.get_proposal_row(actor.tenant_id, actor.rooftop_id, str(run["proposal_id"]))
        cr = (prop or {}).get("commit_result") or {}
        return bool(prop and prop["status"] == "COMMITTED" and isinstance(cr, dict) and cr.get("new_state_version") == state_version)

    @app.get("/api/v1/workshop/overview")
    def workshop_overview(actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        snap, st = _snap_status(actor)
        out = dash.overview(snap, st)
        out["tenant_id"], out["rooftop_id"] = actor.tenant_id, actor.rooftop_id
        out["data_provenance"] = "SYNTHETIC_DEMO_DATA" if cfg.enable_demo_routes else "CONNECTED_SOURCE"
        out["partner_integration"] = "NOT_CONNECTED"
        return out

    @app.get("/api/v1/repair-orders")
    def list_repair_orders(include_completed: bool = False, actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        snap, st = _snap_status(actor)
        return {
            "state_version": snap.state_version,
            "now_min": snap.now_min,
            "repair_orders": dash.repair_orders(snap, st, include_completed=include_completed),
        }

    @app.get("/api/v1/repair-orders/{ro_id}")
    def get_repair_order(ro_id: str, actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
        out = dash.repair_order_detail(snap, ro_id, dash.load_manifest())
        if out is None:
            raise EntityNotFoundError(f"Repair order {ro_id} not found in scope.")
        return out

    @app.get("/api/v1/repair-orders/{ro_id}/component-bindings")
    def get_component_bindings(ro_id: str, actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
        out = dash.component_bindings(snap, ro_id, dash.load_manifest())
        if out is None:
            raise EntityNotFoundError(f"Repair order {ro_id} not found in scope.")
        return out

    @app.get("/api/v1/vehicle/hotspots")
    def get_hotspots(actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        snap, st = _snap_status(actor)
        return dash.hotspots(snap, dash.load_manifest(), st)

    @app.get("/api/v1/vehicle-models/{asset_id}/asset-manifest")
    def get_asset_manifest(asset_id: str, actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        try:
            return dash.load_manifest(asset_id)
        except FileNotFoundError as exc:
            raise EntityNotFoundError(str(exc)) from exc

    @app.get("/api/v1/activity")
    def get_activity(limit: int = 30, actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        return {"items": dash.activity(read_repo.list_audit_rows(actor.tenant_id, actor.rooftop_id), max(1, min(limit, 200)))}

    @app.get("/api/v1/disruptions")
    def get_disruptions(actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        snap, st = _snap_status(actor)
        out = dash.disruptions(snap, read_repo.list_disruption_events(actor.tenant_id, actor.rooftop_id), st)
        b0 = baseline_plans(snap, weights, include_best_rule=False)["B0_wait"]
        run = _latest_run(actor)
        fresh_run = run if _run_is_current(actor, run, snap.state_version) else None
        out["impact_series"] = {
            "planned": dash.completion_curve(snap, snap.operations),
            "after_disruption_no_action": dash.completion_curve(snap, b0.ops),
            "recovered": fresh_run["payload"].get("curves", {}).get("recovered") if fresh_run else None,
            "definition": "cumulative % of the day's ROs whose last job finishes by each hour",
        }
        out["modelled_exposure"] = {
            "no_action_cost": b0.cost.as_dict(),
            **dash.promise_outcomes(snap, b0.ops),
            "label": "modelled exposure if nothing is changed (synthetic data, configured rates); not booked revenue",
        }
        return out

    @app.get("/api/v1/recovery/runs/latest")
    def get_latest_run(actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        run = _latest_run(actor)
        if run is None:
            return {"run": None}
        snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
        prop = read_repo.get_proposal_row(actor.tenant_id, actor.rooftop_id, str(run["proposal_id"])) if run.get("proposal_id") else None
        return {
            "run": {
                "run_id": run["run_id"],
                "state_version": run["state_version"],
                "planner": run["planner"],
                "created_at": run["created_at"],
                "evidence": run["payload"],
            },
            "is_current": _run_is_current(actor, run, snap.state_version),
            "proposal": None
            if prop is None
            else {
                "proposal_id": prop["proposal_id"],
                "status": prop["status"],
                "proposal_hash": prop["proposal_hash"],
                "actions": prop["actions"],
                "expires_at": prop["expires_at"],
            },
        }

    @app.get("/api/v1/proposals/{proposal_id}/assurance")
    def get_assurance(proposal_id: uuid.UUID, actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        row = read_repo.get_proposal_row(actor.tenant_id, actor.rooftop_id, str(proposal_id))
        if row is None:
            raise EntityNotFoundError(f"Proposal {proposal_id} not found in scope.")
        return dash.assurance(row, read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id))

    @app.post("/api/v1/ai/explain")
    def ai_explain(body: ExplainRequest, actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        snap, st = _snap_status(actor)
        run = _latest_run(actor)
        return dash.explain(snap, run if _run_is_current(actor, run, snap.state_version) else None, st, body.ro_id)

    @app.post("/api/v1/whatif")
    def what_if(body: WhatIfRequest, actor: Principal = Depends(current_principal)) -> dict[str, Any]:
        from pravex.services.whatif import run_whatif

        with planner_slots:
            snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
            result: dict[str, Any] = on_planner(run_whatif, snap, body.kind, body.target_id, body.delay_min, weights=weights, budget_s=body.budget_s)
            return result

    @app.post("/api/v1/promise/quote")
    def promise_quote(body: PromiseQuoteRequest, actor: Principal = Depends(managers)) -> dict[str, Any]:
        """Promise Quote: the promise to give at write-up, at 80 / 90 / 95 % confidence, around the live plan."""
        from pravex.services.promise_quote import JobSpec, quote_promise

        snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
        jobs = [JobSpec(j.duration_min, j.required_skill, j.required_bay_capability, j.required_cert, j.vehicle_weight_kg) for j in body.jobs]
        cal = read_repo.get_quote_calibration(actor.tenant_id, actor.rooftop_id)
        return {"state_version": snap.state_version, "now_min": snap.now_min, **quote_promise(snap, jobs, calibration=cal["mapping"] if cal else None)}

    @app.get("/api/v1/promise/calibration")
    def get_quote_calibration(actor: Principal = Depends(managers)) -> dict[str, Any]:
        cal = read_repo.get_quote_calibration(actor.tenant_id, actor.rooftop_id)
        return {"calibrated": cal is not None, **(cal or {})}

    @app.put("/api/v1/promise/calibration")
    def put_quote_calibration(body: QuoteCalibrationRequest, actor: Principal = Depends(require(Role.ADMIN))) -> dict[str, Any]:
        """An admin stores the calibration fitted on this rooftop's own quote history (``fit_calibration``)."""
        mapping = {float(k): float(v) for k, v in body.mapping.items()}
        kernel.set_quote_calibration(actor.tenant_id, actor.rooftop_id, mapping, body.history_quotes)
        return {"calibrated": True, "mapping": mapping, "history_quotes": body.history_quotes}

    # ------------------------------------------------------------ Promise Network
    group_readers = require(Role.SERVICE_MANAGER, Role.GROUP_OPS, Role.ADMIN)

    def _group(actor: Principal, limit: int = 0) -> tuple[Any, list[tuple[Any, Any]]]:
        from pravex.services.promise_network import Store

        rows = read_repo.list_group(actor.tenant_id, actor.rooftop_id)
        if not rows:
            raise HTTPException(status_code=404, detail="This rooftop has not joined a dealer group.")
        stores = [Store(r["rooftop_id"], r["display_name"], float(r["lat"]), float(r["lon"]), r["shares_capacity"]) for r in rows]
        from pravex.services.promise_network import MAX_SISTERS, drive_minutes

        # load only the nearest sharing stores (the ones a quote can use), not the whole group
        home = stores[0]
        sisters = sorted((x for x in stores[1:] if x.shares_capacity), key=lambda x: drive_minutes(home, x))[: limit or MAX_SISTERS]
        out = []
        for st in [home, *sisters]:
            try:
                out.append((st, read_repo.get_snapshot(actor.tenant_id, st.rooftop_id)))
            except EntityNotFoundError:
                continue  # a member that has no live state yet is simply not offered
        return stores[0], out

    def _load(snap: Any) -> dict[str, Any]:
        cal = snap.calendar
        close = cal.overtime_close_min if cal.overtime_approved else cal.close_min
        now = max(snap.now_min, cal.open_min)
        bays = [b for b in snap.bays if b.online]
        cap = max(1, len(bays) * max(0, close - now))
        booked = sum(
            max(0, min(o.end_min, close) - max(o.start_min, now))
            for o in snap.operations
            if o.start_min is not None and o.end_min is not None and o.state.value != "COMPLETED"
        )
        return {"bays_online": len(bays), "booked_to_close_pct": round(100 * booked / cap, 1)}

    @app.get("/api/v1/network")
    def network(actor: Principal = Depends(group_readers)) -> dict[str, Any]:
        """The dealer group this rooftop belongs to: stores, drive time, and how full each is (no customer data)."""
        from pravex.services.promise_network import drive_minutes

        home, members = _group(actor, limit=12)
        return {
            "home": home.rooftop_id,
            "stores": [
                {
                    "rooftop_id": st.rooftop_id,
                    "store": st.display_name,
                    "shares_capacity": st.shares_capacity,
                    "drive_min": 0 if st.rooftop_id == home.rooftop_id else drive_minutes(home, st),
                    **_load(sn),
                }
                for st, sn in members
            ],
        }

    @app.post("/api/v1/network/quote")
    def network_quote_route(body: PromiseQuoteRequest, actor: Principal = Depends(managers)) -> dict[str, Any]:
        """Promise Quote across the dealer group: home first, then sister stores that can take the work today
        without weakening their own promises. Read-only; sister stores share promise times, not customers."""
        from pravex.services.promise_network import network_quote
        from pravex.services.promise_quote import JobSpec

        home, members = _group(actor)
        home_snap = next((sn for st, sn in members if st.rooftop_id == home.rooftop_id), None)
        if home_snap is None:
            raise HTTPException(status_code=404, detail="This rooftop has no live state.")
        jobs = [JobSpec(j.duration_min, j.required_skill, j.required_bay_capability, j.required_cert, j.vehicle_weight_kg) for j in body.jobs]
        cals = {st.rooftop_id: c["mapping"] for st, _ in members if (c := read_repo.get_quote_calibration(actor.tenant_id, st.rooftop_id))}
        return {"state_version": home_snap.state_version, **network_quote(home, home_snap, members, jobs, calibrations=cals)}

    @app.put("/api/v1/network/membership")
    def network_membership(body: NetworkMembershipRequest, actor: Principal = Depends(require(Role.ADMIN))) -> dict[str, Any]:
        """An admin puts this rooftop in a dealer group (or takes its capacity out of sharing)."""
        kernel.set_group_membership(
            actor.tenant_id,
            actor.rooftop_id,
            group_id=body.group_id,
            display_name=body.display_name,
            lat=body.lat,
            lon=body.lon,
            shares_capacity=body.shares_capacity,
        )
        return {"rooftop_id": actor.rooftop_id, **body.model_dump()}

    # ------------------------------------------------------------ PRAVEX Cabin (vehicle owner, customer-scoped)
    from pravex.services import cabin as cab

    customer = require(Role.CUSTOMER)

    @app.get("/api/v1/cabin/vehicle")
    def cabin_vehicle(actor: Principal = Depends(customer)) -> dict[str, Any]:
        return cab.vehicle_summary(read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id), actor.vehicle_scope)

    @app.get("/api/v1/cabin/asset-manifest")
    def cabin_manifest(actor: Principal = Depends(customer)) -> dict[str, Any]:
        return dash.load_manifest()

    @app.post("/api/v1/cabin/report/analyse")
    def cabin_analyse(body: CabinReportRequest, actor: Principal = Depends(customer)) -> dict[str, Any]:
        a = cab.analyse_report(body.text)
        out = a.as_dict()
        out["slots"] = cab.public_slots(cab.find_slots(read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id), a.system)) if a.system else []
        return out

    @app.post("/api/v1/cabin/appointments")
    def cabin_book(body: CabinBookRequest, actor: Principal = Depends(customer)) -> dict[str, Any]:
        snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
        a = cab.analyse_report(body.text)  # re-derived on the server: the client never chooses the system or the bay
        if a.system is None:
            raise HTTPException(status_code=422, detail=a.needs or "Describe what you notice first.")
        st = dash.ro_statuses(snap)
        open_mine = [r for r in snap.repair_orders if r.vehicle_token == actor.vehicle_scope and st[r.ro_id].status != "COMPLETED"]
        if sum(1 for r in open_mine if r.ro_id.startswith("RO-4")) >= 2:
            raise HTTPException(status_code=429, detail="You already have open bookings; your advisor will contact you.")
        slot = next((x for x in cab.find_slots(snap, a.system, limit=8) if x["start_min"] == body.slot_start_min), None)
        if slot is None:
            raise HTTPException(status_code=409, detail="That time is no longer free. Pick another slot.")
        ro, ops = cab.build_appointment(snap, str(actor.vehicle_scope), a, slot)
        version = kernel.apply_appointment(actor, ro, ops, source="cabin_booking_via_dms")
        return {
            "ro_id": ro.ro_id,
            "start_min": slot["start_min"],
            "end_min": slot["end_min"],
            "promise_min": ro.promise_min,
            "state_version": version,
            "analysis": a.as_dict(),
        }

    @app.get("/api/v1/cabin/ro/{ro_id}")
    def cabin_ro(ro_id: str, actor: Principal = Depends(customer)) -> dict[str, Any]:
        return cab.customer_ro(read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id), ro_id, actor.vehicle_scope)

    @app.get("/api/v1/cabin/ro/{ro_id}/handover")
    def cabin_handover(ro_id: str, actor: Principal = Depends(customer)) -> dict[str, Any]:
        snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
        committed = []
        for run in read_repo.list_recovery_runs(actor.tenant_id, actor.rooftop_id):
            if run.get("proposal_id"):
                row = read_repo.get_proposal_row(actor.tenant_id, actor.rooftop_id, str(run["proposal_id"]))
                if row and row["status"] == "COMMITTED":
                    committed.append(row)
        rows = read_repo.list_audit_rows(actor.tenant_id, actor.rooftop_id)
        return cab.handover(snap, ro_id, actor.vehicle_scope, committed_proposals=committed, audit_head=str(rows[-1]["row_hash"]) if rows else None)

    # ------------------------------------------------------------ dev-only demo routes
    if cfg.enable_demo_routes:

        @app.post("/api/v1/demo/cabin-session")
        def cabin_session(body: CabinSessionRequest | None = None) -> dict[str, Any]:
            """Dev-only: a customer token scoped to the vehicle on one hub-demo RO (default RO-207)."""
            import jwt

            ro_id = body.ro_id if body else "RO-207"
            snap = read_repo.get_snapshot("tenant-demo", "roof-hub")
            ro = next((r for r in snap.repair_orders if r.ro_id == ro_id), None)
            if ro is None:
                raise EntityNotFoundError(f"{ro_id} is not in the hub demo; load the hub fixture first.")
            now = int(time.time())
            claims = {
                "sub": "driver-demo",
                "role": "customer",
                "tenant_id": "tenant-demo",
                "rooftop_id": "roof-hub",
                "vehicle_token": ro.vehicle_token,
                "iss": cfg.jwt_issuer,
                "aud": cfg.jwt_audience,
                "iat": now,
                "exp": now + 4 * 3600,
            }
            return {"token": jwt.encode(claims, cfg.jwt_secret, algorithm="HS256"), "ro_id": ro_id, "role": "customer", "expires_in_s": 4 * 3600}

        @app.post("/api/v1/demo/complete-ro")
        def complete_ro(body: CompleteRoRequest, actor: Principal = Depends(managers)) -> dict[str, Any]:
            """Dev-only: the technician closes every open job on an RO in the DMS; PRAVEX mirrors it (SOURCE_SYNC)."""
            snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
            open_ops = [o for o in snap.operations if o.ro_id == body.ro_id and o.state != OperationState.COMPLETED]
            if not open_ops:
                raise EntityNotFoundError(f"{body.ro_id} has no open jobs in scope.")
            # the jobs play out in order: each starts no earlier than its plan, its parts and the job before it
            parts_ready = {p.part_id: p.ready_at_min for p in snap.parts}
            closes = []
            cursor = 0
            for o in sorted(open_ops, key=lambda x: (x.start_min if x.start_min is not None else 10**6, x.op_id)):
                need = max((parts_ready.get(r.part_id, r.eta_p90_min or 0) for r in o.required_parts), default=0)
                start = max(o.start_min if o.start_min is not None else snap.now_min, need, cursor)
                end = start + o.duration_min
                closes.append((o.op_id, start, end))
                cursor = end
            version = kernel.apply_job_completion(actor, closes, source="simulated_dms_job_close")
            return {"ro_id": body.ro_id, "completed_op_ids": [c[0] for c in closes], "state_version": version}

        @app.post("/api/v1/demo/session")
        def demo_session() -> dict[str, Any]:
            """Dev-only: a short-lived manager token for the hub demo rooftop (refused outside dev by config)."""
            import jwt

            now = int(time.time())
            claims = {
                "sub": "mgr-hub-demo",
                "role": "service_manager",
                "tenant_id": "tenant-demo",
                "rooftop_id": "roof-hub",
                "iss": cfg.jwt_issuer,
                "aud": cfg.jwt_audience,
                "iat": now,
                "exp": now + 4 * 3600,
            }
            return {
                "token": jwt.encode(claims, cfg.jwt_secret, algorithm="HS256"),
                "tenant_id": "tenant-demo",
                "rooftop_id": "roof-hub",
                "sub": "mgr-hub-demo",
                "role": "service_manager",
                "expires_in_s": 4 * 3600,
            }

        @app.post("/api/v1/demo/hub-fixture")
        def load_hub_fixture(body: HubFixtureRequest | None = None, actor: Principal = Depends(managers)) -> dict[str, Any]:
            from datetime import datetime

            from pravex.domain.events import DisruptionEvent, DisruptionType
            from pravex.sim.fixtures import HUB_SEED, build_hub_fixture

            seed = body.seed if body and body.seed is not None else HUB_SEED
            snap, specs = build_hub_fixture(actor.tenant_id, actor.rooftop_id, seed)
            kernel.seed_rooftop(snap)
            stamp = uuid.uuid4().hex[:8]
            for i, d in enumerate(specs):
                kernel.ingest_event(
                    DisruptionEvent(
                        event_id=f"EV-{stamp}-{i}",
                        tenant_id=actor.tenant_id,
                        rooftop_id=actor.rooftop_id,
                        idempotency_key=f"hub-{stamp}-{i}",
                        disruption_type=DisruptionType(d["kind"]),
                        target_id=d["target_id"],
                        delay_min=int(d.get("slip_min", 0)),
                        revised_eta_min=d.get("new_eta_min"),
                        source="synthetic_hub_fixture",
                        observed_at=datetime.now(UTC),
                    ),
                    actor,
                )
            fresh = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
            return {
                "seed": seed,
                "state_version": fresh.state_version,
                "disruptions": specs,
                "repair_orders": len(fresh.repair_orders),
                "now_min": fresh.now_min,
            }

        @app.post("/api/v1/demo/engine-finding")
        def engine_finding(actor: Principal = Depends(managers)) -> dict[str, Any]:
            """Simulates the DMS syncing RO-318's technician finding (S-ENGINE-01): SUBSYSTEM_ONLY -> EXACT_PART."""
            from pravex.sim.fixtures import ENGINE_FINDING, ENGINE_RO

            snap = read_repo.get_snapshot(actor.tenant_id, actor.rooftop_id)
            op = next((o for o in snap.operations if o.ro_id == ENGINE_RO and o.state != OperationState.COMPLETED), None)
            if op is None:
                raise EntityNotFoundError(f"{ENGINE_RO} has no open job in scope; load the hub fixture first.")
            version = kernel.apply_source_update(actor, op.op_id, dict(ENGINE_FINDING), source="simulated_dms_technician_finding")
            return {"ro_id": ENGINE_RO, "op_id": op.op_id, "state_version": version, "mapping_state": ENGINE_FINDING["mapping_state"]}

        @app.post("/api/v1/demo/scenario")
        def load_scenario(body: LoadScenarioRequest, actor: Principal = Depends(managers)) -> dict[str, Any]:
            from pravex.sim.generator import generate_scenario

            sc = generate_scenario(body.seed, body.archetype, tenant_id=actor.tenant_id, rooftop_id=actor.rooftop_id)
            kernel.seed_rooftop(sc.snapshot)
            return {
                "seed": sc.seed,
                "archetype": sc.archetype,
                "state_version": sc.snapshot.state_version,
                "disruptions": [{"kind": d.kind, "target_id": d.target_id, **d.detail} for d in sc.disruptions],
                "counts": {
                    "repair_orders": len(sc.snapshot.repair_orders),
                    "jobs": len(sc.snapshot.operations),
                    "supplier_offers": len(sc.snapshot.supplier_offers),
                },
            }

        @app.post("/api/v1/demo/network")
        def load_demo_network(actor: Principal = Depends(managers)) -> dict[str, Any]:
            """Three sister stores with their own synthetic days, and a dealer group of four (demo only)."""
            from pravex.sim.generator import generate_scenario

            sites = [("Central", 12.972, 77.594), ("East", 12.958, 77.648), ("North", 13.035, 77.597), ("South", 12.905, 77.585)]
            made = []
            for k, (name, la, lo) in enumerate(sites):
                rid = actor.rooftop_id if k == 0 else f"{actor.rooftop_id}-{name.lower()}"[:64]
                if k > 0:
                    sc = generate_scenario(7700 + k, "small" if k != 2 else "metro", tenant_id=actor.tenant_id, rooftop_id=rid, n_disruptions=0)
                    kernel.seed_rooftop(sc.snapshot)
                kernel.set_group_membership(actor.tenant_id, rid, group_id=f"group-{actor.tenant_id}"[:48], display_name=f"Store {name}", lat=la, lon=lo)
                made.append(rid)
            return {"group": made}

        @app.post("/api/v1/demo/outbox/drain")
        def drain_outbox(actor: Principal = Depends(managers)) -> dict[str, Any]:
            from pravex.adapters.simulated_dms import ShadowDmsAdapter
            from pravex.outbox.worker import OutboxWorker

            worker = OutboxWorker(db, ShadowDmsAdapter())
            total = {"sent": 0, "uncertain": 0, "failed": 0, "dead_letter": 0}
            for _ in range(100):  # bounded: 100 batches x 20 intents
                counts = worker.run_once(actor.tenant_id, actor.rooftop_id)
                for k, v in counts.items():
                    total[k] += v
                if sum(counts.values()) == 0:
                    break
            return {"run": total, "reconcile": worker.reconcile_uncertain(actor.tenant_id, actor.rooftop_id)}

    app.state.kernel = kernel
    app.state.db = db
    # ------------------------------------------------------------ optional: serve the built Operations Hub
    if cfg.web_dist:
        from pathlib import Path

        from fastapi.staticfiles import StaticFiles

        dist = Path(cfg.web_dist)
        if not (dist / "index.html").exists():
            raise RuntimeError(f"PRAVEX_WEB_DIST={dist} has no index.html; run `npm run build` in frontend/")
        app.mount("/", StaticFiles(directory=dist, html=True), name="hub")  # mounted last: /api routes win

    return app
