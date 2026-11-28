"""/api/v2 - the reengineered engines exposed through the app. Engines only propose; PlanLedger (Promise Kernel) commits."""
from __future__ import annotations
import json, os, threading
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from app.planner.rooftop import Registry
from app.planner.recover import FAMILIES, SEVERITY

DATA_DIR = Path(os.getenv("PRAVEX_DATA_DIR", Path(__file__).resolve().parents[2] / "data"))
ROLE_MAP = {"service_manager": "SERVICE_MANAGER", "fixed_ops_director": "SERVICE_MANAGER", "workshop_controller": "SERVICE_ADVISOR"}
BENCH_FILES = {"plan": "bench_v4_plan.json", "recover": "bench_v4_recover.json", "quote": "bench_v4_quote.json", "assure": "bench_v4_assure.json"}


def _outbox_digest(outbox: list[dict]) -> str:
    import hashlib
    return hashlib.sha256(json.dumps(outbox, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


class CreateRooftop(BaseModel):
    seed: int = Field(7, ge=0, le=10**6); days: int = Field(3, ge=1, le=6); rho: float = Field(0.8, ge=0.3, le=1.0)
    profile: str = Field("typical", pattern="^(tight|typical|lenient)$")


class PlanRequest(BaseModel):
    use_cpsat: bool = True; time_per_day: float = Field(2.0, ge=0.2, le=10)


class DisruptRequest(BaseModel):
    family: str; severity: str = "standard"; seed: int | None = None


class ApproveRequest(BaseModel):
    decision: str = Field("APPROVE", pattern="^(APPROVE|REJECT)$"); reason: str = Field("", max_length=500)


def build_router(actor_context, persistence_path=None) -> APIRouter:
    r = APIRouter(prefix="/api/v2", tags=["engine-v2"])
    reg = Registry(persistence_path); busy = threading.Lock()

    def sess(actor):
        s = reg.get(actor.tenant_id, actor.rooftop_id)
        if s is None: raise HTTPException(404, detail={"code": "NO_ROOFTOP", "message": "POST /api/v2/rooftop first"})
        return s

    def ledger_actor(actor):
        return {"id": actor.actor_id, "type": "HUMAN", "role": ROLE_MAP.get(actor.role, "VIEWER"), "tenant_id": actor.tenant_id, "rooftop_id": actor.rooftop_id}

    @r.get("/engine/info")
    def info():
        try:
            import ortools; ort = ortools.__version__
        except ImportError:
            ort = None
        return {"engines": [{"id": "A", "name": "Promise-first EDD with gap-filling", "role": "fast incumbent"},
                            {"id": "B", "name": "Ejection-chain repair", "role": "local trades, priority-aware"},
                            {"id": "C", "name": "CP-SAT per-day on-time selection", "role": "exact selection, seeded by A", "available": ort is not None},
                            {"id": "V", "name": "Independent verifier", "role": "gate; never trusts A/B/C"},
                            {"id": "K", "name": "Promise Kernel (PlanLedger)", "role": "sole commit authority"}],
                "ortools": ort, "disruption_families": list(FAMILIES), "severities": list(SEVERITY), "evidence": "SYNTHETIC"}

    @r.post("/rooftop")
    def create(body: CreateRooftop, actor=Depends(actor_context)):
        with busy:
            s = reg.create(actor.tenant_id, actor.rooftop_id, seed=body.seed, days=body.days, rho=body.rho, profile=body.profile)
            reg.save()
        return s.summary()

    @r.get("/rooftop")
    def get(actor=Depends(actor_context)):
        with busy:
            return sess(actor).summary()

    @r.get("/rooftop/schedule")
    def schedule(limit: int = 300, actor=Depends(actor_context)):
        with busy:
            return {"rows": sess(actor).schedule_view(min(limit, 1000))}

    @r.post("/rooftop/plan")
    def plan(body: PlanRequest, actor=Depends(actor_context)):
        s = sess(actor)
        with busy:
            result = s.plan(use_cpsat=body.use_cpsat, time_per_day=body.time_per_day, kind="PLAN")
            reg.save()
            return result

    @r.post("/rooftop/disrupt")
    def disrupt(body: DisruptRequest, actor=Depends(actor_context)):
        s = sess(actor)
        if body.family not in FAMILIES or body.severity not in SEVERITY:
            raise HTTPException(422, detail={"code": "BAD_DISRUPTION", "message": f"family in {FAMILIES}, severity in {list(SEVERITY)}"})
        with busy:
            result = s.disrupt(body.family, body.severity, body.seed)
            reg.save()
            return result

    @r.post("/rooftop/recover")
    def recover(body: PlanRequest, actor=Depends(actor_context)):
        s = sess(actor)
        with busy:
            result = s.plan(use_cpsat=body.use_cpsat, time_per_day=body.time_per_day, kind="RECOVERY")
            reg.save()
            return result

    @r.post("/rooftop/proposals/{proposal_id}/approve")
    def approve(proposal_id: str, body: ApproveRequest, actor=Depends(actor_context)):
        with busy:
            res = sess(actor).approve(proposal_id, ledger_actor(actor), body.decision, body.reason)
            reg.save()
        if res.get("code") == "PROPOSAL_NOT_FOUND": raise HTTPException(404, detail=res)
        if not res["ok"] and not res.get("duplicate") and body.decision == "APPROVE":
            raise HTTPException(409 if res["code"] == "STALE_READ_SET" else 422 if res["code"] != "AUTHORITY_DENIED" else 403, detail=res)
        return res

    @r.get("/rooftop/proposals/{proposal_id}")
    def proposal_detail(proposal_id: str, actor=Depends(actor_context)):
        with busy:
            s = sess(actor)
            rec = s.proposals.get(proposal_id)
            if rec is None:
                raise HTTPException(404, detail={"code": "PROPOSAL_NOT_FOUND", "message": "Proposal not found"})
            return {"proposal_id": proposal_id, "status": rec["status"], "kind": rec["kind"],
                    "summary": rec["summary"], "change_set": rec["payload"]["changes"],
                    "before": rec["before_metrics"], "after": rec["after_metrics"],
                    "verification": rec.get("verification"), "read_set": rec["payload"]["read_set"],
                    "expires_at": rec["payload"]["expires_at"], "created_at": rec["created_at"]}

    @r.post("/rooftop/arena/run")
    def arena_run(actor=Depends(actor_context)):
        with busy:
            s = sess(actor)
            first = s.plan(use_cpsat=False, time_per_day=0.5, kind="PLAN")
            second = s.plan(use_cpsat=False, time_per_day=0.5, kind="PLAN")
            commit_a = s.approve(first["proposal_id"], ledger_actor(actor), "APPROVE", "Agent Arena first-writer proposal")
            if not commit_a.get("ok"):
                reg.save()
                raise HTTPException(409, detail={"code": commit_a.get("code"), "message": "First proposal could not commit"})
            before_hash = s.L.digest()
            before_outbox = len(s.L.outbox)
            before_outbox_hash = _outbox_digest(s.L.outbox)
            audit_before = len(s.L.audit)
            reject_b = s.approve(second["proposal_id"], ledger_actor(actor), "APPROVE", "Agent Arena stale contender")
            after_hash = s.L.digest()
            after_outbox = len(s.L.outbox)
            after_outbox_hash = _outbox_digest(s.L.outbox)
            result = {"first": {"proposal_id": first["proposal_id"], "code": commit_a["code"], "plan_version": commit_a["plan_version"]},
                     "second": {"proposal_id": second["proposal_id"], "code": reject_b["code"], "ok": reject_b["ok"]},
                     "before_hash": before_hash, "after_hash": after_hash,
                     "before_outbox": before_outbox, "after_outbox": after_outbox,
                     "before_outbox_hash": before_outbox_hash, "after_outbox_hash": after_outbox_hash,
                     "rejection_audit_events": len(s.L.audit) - audit_before,
                     "zero_side_effects": before_hash == after_hash and before_outbox == after_outbox and before_outbox_hash == after_outbox_hash,
                     "audit_chain": s.L.verify_audit_chain()}
            s.last_arena = result
            reg.save()
            return result

    @r.get("/rooftop/audit")
    def audit(actor=Depends(actor_context)):
        with busy:
            s = sess(actor); return {"audit": s.L.audit[-200:], "history": s.history[-100:],
                                     "outbox": s.L.outbox[-100:], "chain": s.L.verify_audit_chain()}

    @r.post("/rooftop/dispatch")
    def dispatch(actor=Depends(actor_context)):
        with busy:
            result = sess(actor).L.dispatch(uncertain_every=7)
            reg.save()
            return result

    @r.get("/benchmarks/{module}")
    def stored(module: str):
        f = BENCH_FILES.get(module)
        if not f: raise HTTPException(404, detail={"code": "UNKNOWN_MODULE", "modules": list(BENCH_FILES)})
        p = DATA_DIR / f
        if not p.exists(): raise HTTPException(404, detail={"code": "BENCHMARK_NOT_RUN", "message": f"{f} missing; run `make engine-bench`"})
        return json.loads(p.read_text())

    @r.post("/assure/run")
    def assure_run(trials: int = 15):
        from app.planner.assure import run_fault_injection
        with busy:
            return run_fault_injection(trials_per_fault=max(3, min(trials, 60)), valid_trials=60, contention_rounds=12)

    @r.post("/benchmarks/plan/run")
    def plan_run(seeds: int = 2, orders: int = 600):
        """Live mini-reproduction from the running build (small by design: 1 CPU). Full study: `make engine-bench`."""
        from app.planner.bench_v4 import run_cell
        seeds = max(1, min(seeds, 4)); orders = max(200, min(orders, 1500))
        with busy:
            return run_cell("typical", 0.8, list(range(1, seeds + 1)), orders=orders, time_per_day=2.0, log=lambda s: None)
    return r
