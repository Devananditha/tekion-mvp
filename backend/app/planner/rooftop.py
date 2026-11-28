"""Stateful rooftop session: the end-to-end path  ingest -> plan (engines) -> verify -> approve -> commit -> outbox -> analytics.
The engines only ever produce a *proposal*; PlanLedger (the Promise Kernel) is the sole authority that changes state."""
from __future__ import annotations
import json, os, tempfile, threading, time
from dataclasses import fields, is_dataclass, replace
from pathlib import Path
from uuid import uuid4
from .model import DAY, Job, Tech, Bay
from .workload import make_workload
from .dispatch import Plan, schedule
from .metrics import evaluate, ceilings
from .verify import verify_schedule
from .repair import set_bias
from .ensemble import plan_ensemble
from .ledger import PlanLedger, Result
from .recover import make_disruption, apply_disruption, split_frozen, policy_patch, _replan_jobs, _score, FAMILIES, EXPRESS_FREIGHT_USD, PROMISE_VALUE_USD
import itertools


_PERSISTED_TYPES = {"Job": Job, "Tech": Tech, "Bay": Bay, "Result": Result}


def _pack(value):
    if is_dataclass(value):
        return {"$type": type(value).__name__, "fields": {f.name: _pack(getattr(value, f.name)) for f in fields(value)}}
    if isinstance(value, frozenset):
        return {"$set": [_pack(v) for v in sorted(value, key=repr)], "frozen": True}
    if isinstance(value, set):
        return {"$set": [_pack(v) for v in sorted(value, key=repr)], "frozen": False}
    if isinstance(value, tuple):
        return {"$tuple": [_pack(v) for v in value]}
    if isinstance(value, dict):
        return {str(k): _pack(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_pack(v) for v in value]
    return value


def _unpack(value):
    if isinstance(value, list):
        return [_unpack(v) for v in value]
    if not isinstance(value, dict):
        return value
    if "$tuple" in value:
        return tuple(_unpack(v) for v in value["$tuple"])
    if "$set" in value:
        values = (_unpack(v) for v in value["$set"])
        return frozenset(values) if value.get("frozen") else set(values)
    if "$type" in value:
        cls = _PERSISTED_TYPES.get(value["$type"])
        if cls is None:
            raise ValueError(f"Unsupported persisted type: {value['$type']}")
        return cls(**{k: _unpack(v) for k, v in value["fields"].items()})
    return {k: _unpack(v) for k, v in value.items()}


class RooftopSession:
    def __init__(self, tenant_id: str, rooftop_id: str, seed: int = 7, days: int = 3, rho: float = 0.8, profile: str = "typical"):
        n = max(60, int(round(days * 68 * rho / 0.8)))
        jobs, techs, bays, meta = make_workload(seed, n, rho, profile, disruptions=False)
        self.meta = {**meta, "days_requested": days}
        asis = schedule(jobs, techs, bays, "FIFO", gap_fill=False, rollover=False)      # what the shop does today (v1 semantics)
        self.L = PlanLedger(tenant_id, rooftop_id, jobs, techs, bays, asis.asg)
        self.ceiling = ceilings(jobs, techs, bays)
        self.proposals: dict[str, dict] = {}
        self.seed = seed; self.created = time.time(); self.history: list[dict] = []
        self.last_disruption: dict | None = None; self.last_arena: dict | None = None
        self.initial = self.metrics()
        self.initial_asg = dict(self.L.asg)
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- views
    def metrics(self) -> dict:
        L = self.L; jobs = list(L.jobs.values())
        m = evaluate(jobs, L.techs, L.bays, L.asg, ceilings(jobs, L.techs, L.bays))
        v = verify_schedule(jobs, L.techs, L.bays, L.asg)
        m.update(valid=v["valid"], violation_count=v["violation_count"], plan_version=L.version, op_time=L.op_time)
        return m

    def summary(self) -> dict:
        L = self.L
        return {"tenant_id": L.tenant_id, "rooftop_id": L.rooftop_id, "meta": self.meta, "plan_version": L.version, "op_time": L.op_time,
                "technicians": len(L.techs), "bays": len(L.bays), "orders": len(L.jobs), "scheduled": len(L.asg),
                "metrics": self.metrics(), "initial_metrics": self.initial, "outbox": {"events": len(L.outbox),
                "by_status": {s: sum(1 for e in L.outbox if e["status"] == s) for s in {e["status"] for e in L.outbox}}},
                "proposals": [{k: p[k] for k in ("proposal_id", "status", "kind", "created_at", "summary")} for p in self.proposals.values()],
                "last_disruption": self.last_disruption, "last_arena": self.last_arena}

    def schedule_view(self, limit: int = 400) -> list[dict]:
        L = self.L; out = []
        for jid, (a, ti, bi) in sorted(L.asg.items(), key=lambda kv: kv[1][0])[:limit]:
            j = L.jobs[jid]
            out.append({"job_id": jid, "start": a, "end": a + j.dur, "promise": j.promise, "tech": L.techs[ti].id, "bay": L.bays[bi].id,
                        "on_time": a + j.dur <= j.promise, "priority_weight": j.w, "frozen": a < L.op_time})
        return out

    # ---------------------------------------------------------------- engines -> proposal
    def _frozen_rest(self):
        L = self.L; jobs = list(L.jobs.values()); frozen, rest = [], []
        for j in jobs:
            s = L.asg.get(j.id)
            if j.blocked: continue
            if s is not None and s[0] < L.op_time: frozen.append((j, s))
            else: rest.append(j)
        return frozen, rest

    def plan(self, *, use_cpsat: bool = True, time_per_day: float = 2.0, kind: str = "PLAN") -> dict:
        set_bias(0.3); L = self.L; t = L.op_time
        frozen, rest = self._frozen_rest()
        rest2 = _replan_jobs(rest, t)
        before = self.metrics()
        r = plan_ensemble(rest2, L.techs, L.bays, time_per_day=time_per_day, use_cpsat=use_cpsat, frozen=frozen)
        asg = r["plan"].asg
        patch_info = None
        if kind != "PLAN":      # recovery: also consider the minimal patch of the committed plan; keep the better verified one
            base = Plan(L.techs, L.bays)
            for jid, s in L.asg.items(): base.place(L.jobs[jid], s)
            pt = policy_patch(list(L.jobs.values()), L.techs, L.bays, base, t)
            allj = list(L.jobs.values())
            if verify_schedule(allj, L.techs, L.bays, pt.asg)["valid"] and _score(pt, allj) > _score(r["plan"], allj):
                asg = pt.asg; patch_info = "PATCH"
        changes = [{"job_id": jid, "start": s[0], "tech": s[1], "bay": s[2]} for jid, s in sorted(asg.items()) if L.asg.get(jid) != tuple(s)]
        jobs = list(L.jobs.values())
        v = verify_schedule(jobs, L.techs, L.bays, asg)
        after = evaluate(jobs, L.techs, L.bays, asg, ceilings(jobs, L.techs, L.bays))
        pid = str(uuid4())
        prop = L.make_proposal(changes, idempotency_key=pid, proposer="pravex-engine-ensemble", source_event_ids=[f"EVT-{kind}-{L.version}"], ttl=10_000)
        prop["proposal_id"] = pid
        self.proposals[pid] = {"proposal_id": pid, "status": "PROPOSED", "kind": kind, "created_at": time.time(), "payload": prop,
                               "summary": {"changes": len(changes), "on_time_before_pct": before["on_time_all_pct"], "on_time_after_pct": after["on_time_all_pct"],
                                           "engine": patch_info or r["log"]["chosen"], "verified": v["valid"]},
                               "engine_log": r["log"], "after_metrics": after, "before_metrics": before, "verification": v}
        return {"proposal_id": pid, "kind": kind, "status": "PROPOSED", "changes": len(changes), "engine": patch_info or r["log"]["chosen"],
                "engine_log": {k: v for k, v in r["log"].items() if k != "C_days"}, "cpsat_days": [{k: d[k] for k in ("day", "status", "n", "selected")} for d in r["log"].get("C_days", [])],
                "before": before, "after": after, "verification": v, "read_set": prop["read_set"], "expires_at": prop["expires_at"], "change_set": changes}

    def approve(self, proposal_id: str, actor: dict, decision: str = "APPROVE", reason: str = "") -> dict:
        rec = self.proposals.get(proposal_id)
        if rec is None:
            return {"ok": False, "code": "PROPOSAL_NOT_FOUND"}
        r = self.L.submit(rec["payload"], {**actor, "approval_reason": reason}, decision)
        if r.ok and not r.duplicate: rec["status"] = "COMMITTED"
        elif not r.ok and r.code in ("STALE_READ_SET", "VERIFICATION_FAILED", "REJECTED_BY_HUMAN", "AUTHORITY_DENIED") and rec["status"] == "PROPOSED":
            rec["status"] = "STALE" if r.code == "STALE_READ_SET" else "REJECTED"
        self.history.append({"proposal_id": proposal_id, "code": r.code, "ok": r.ok, "version": self.L.version, "t": time.time()})
        return {"ok": r.ok, "code": r.code, "duplicate": r.duplicate, "detail": r.detail, "metrics": self.metrics(), "plan_version": self.L.version,
                "outbox_events": len(self.L.outbox)}

    # ---------------------------------------------------------------- disruption
    def disrupt(self, family: str, severity: str = "standard", seed: int | None = None) -> dict:
        if family not in FAMILIES: raise ValueError(f"unknown family {family}")
        L = self.L; seed = self.seed if seed is None else seed
        t = max(L.op_time, DAY + 600 if self.meta["days"] >= 2 else 600)
        base = Plan(L.techs, L.bays)
        for jid, s in L.asg.items(): base.place(L.jobs[jid], s)
        jobs = list(L.jobs.values())
        d = make_disruption(family, seed, jobs, L.techs, L.bays, base, t, severity)
        pre = self.metrics()
        express = {}
        if family == "PARTS_DELAY":                                   # supplier choice is decided at proposal time; ingest the standard delay now
            pass
        j2, t2, b2 = apply_disruption(d, jobs, L.techs, L.bays, express)
        touched_j = {jid for jid in (it.get("job") for it in d.detail["items"]) if jid}
        touched_r = {f"T{it['tech']}" for it in d.detail["items"] if "tech" in it} | {f"B{it['bay']}" for it in d.detail["items"] if "bay" in it}
        L.apply_world_change(j2, t2, b2, touched_j, touched_r, op_time=t, event=f"DISRUPTION_{family}")
        base2 = Plan(L.techs, L.bays)
        for jid, sl in L.asg.items(): base2.place(L.jobs[jid], sl)
        patched = policy_patch(list(L.jobs.values()), L.techs, L.bays, base2, t)   # what a dispatcher's manual patch would achieve
        jl = list(L.jobs.values())
        post = evaluate(jl, L.techs, L.bays, patched.asg, ceilings(jl, L.techs, L.bays))
        post["note"] = "manual-patch outcome (invalidated bookings re-slotted into gaps); committed plan is unchanged until a recovery proposal is approved"
        # blast radius: committed assignments that are no longer valid
        v = verify_schedule(list(L.jobs.values()), L.techs, L.bays, L.asg)
        broken = sorted({x[1] if isinstance(x[1], str) and "|" not in x[1] else str(x[1]).split("|")[0] for x in v["violations"]})
        self.history.append({"event": f"DISRUPTION_{family}", "severity": severity, "version": L.version, "t": time.time()})
        result = {"family": family, "severity": severity, "op_time": t, "detail": d.detail, "plan_version": L.version,
                  "blast_radius": {"invalid_assignments": v["violation_count"], "example_jobs": broken[:8], "violations": v["violations"][:6]},
                  "unmitigated_metrics": post, "pre_disruption_metrics": pre}
        self.last_disruption = result
        return result


    def snapshot(self) -> dict:
        L = self.L
        return {
            "schema_version": 1,
            "tenant_id": L.tenant_id,
            "rooftop_id": L.rooftop_id,
            "session": _pack({"meta": self.meta, "seed": self.seed, "created": self.created, "history": self.history,
                             "initial": self.initial, "initial_asg": self.initial_asg, "ceiling": self.ceiling,
                             "proposals": self.proposals, "last_disruption": self.last_disruption,
                             "last_arena": self.last_arena}),
            "ledger": _pack({"jobs": list(L.jobs.values()), "techs": L.techs, "bays": L.bays, "asg": L.asg,
                             "version": L.version, "job_v": L.job_v, "res_v": L.res_v, "outbox": L.outbox,
                             "audit": L.audit, "idem": L.idem, "now": L.now, "op_time": L.op_time,
                             "off": L._off}),
        }

    @classmethod
    def from_snapshot(cls, snapshot: dict) -> "RooftopSession":
        if snapshot.get("schema_version") != 1:
            raise ValueError("Unsupported v2 rooftop snapshot schema")
        session_data = _unpack(snapshot["session"])
        ledger_data = _unpack(snapshot["ledger"])
        jobs, techs, bays = ledger_data["jobs"], ledger_data["techs"], ledger_data["bays"]
        obj = cls.__new__(cls)
        obj.meta = session_data["meta"]
        obj.seed = session_data["seed"]
        obj.created = session_data["created"]
        obj.history = session_data["history"]
        obj.initial = session_data["initial"]
        obj.initial_asg = session_data["initial_asg"]
        obj.ceiling = session_data["ceiling"]
        obj.proposals = session_data["proposals"]
        obj.last_disruption = session_data.get("last_disruption")
        obj.last_arena = session_data.get("last_arena")
        L = PlanLedger(snapshot["tenant_id"], snapshot["rooftop_id"], jobs, techs, bays, ledger_data["asg"])
        L.version = ledger_data["version"]
        L.job_v = ledger_data["job_v"]
        L.res_v = ledger_data["res_v"]
        L.outbox = ledger_data["outbox"]
        L.audit = ledger_data["audit"]
        L.idem = ledger_data["idem"]
        L.now = ledger_data["now"]
        L.op_time = ledger_data["op_time"]
        L._off = ledger_data["off"]
        obj.L = L
        obj._lock = threading.Lock()
        return obj


class Registry:
    def __init__(self, path: str | Path | None = None):
        default_path = Path(os.getenv("PRAVEX_V2_STATE_PATH") or Path(__file__).resolve().parents[3] / "data" / "v2_rooftop_sessions.json")
        self.path = Path(path) if path else default_path
        self.sessions: dict[tuple, RooftopSession] = {}
        self.lock = threading.RLock()
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data.get("schema_version") != 1:
                raise ValueError("Unsupported registry schema")
            for snapshot in data.get("sessions", []):
                session = RooftopSession.from_snapshot(snapshot)
                self.sessions[(snapshot["tenant_id"], snapshot["rooftop_id"])] = session
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Could not safely restore v2 rooftop state from {self.path}: {exc}") from exc

    def save(self) -> None:
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = {"schema_version": 1, "sessions": [session.snapshot() for session in self.sessions.values()]}
            fd, temp_name = tempfile.mkstemp(prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(payload, handle, separators=(",", ":"), sort_keys=True, allow_nan=False)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp_name, self.path)
            finally:
                if os.path.exists(temp_name):
                    os.unlink(temp_name)

    def get(self, tenant: str, rooftop: str) -> RooftopSession | None:
        with self.lock:
            return self.sessions.get((tenant, rooftop))

    def create(self, tenant: str, rooftop: str, **kw) -> RooftopSession:
        with self.lock:
            session = RooftopSession(tenant, rooftop, **kw)
            self.sessions[(tenant, rooftop)] = session
            return session
