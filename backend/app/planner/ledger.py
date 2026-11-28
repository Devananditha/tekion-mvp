"""Promise Kernel for planner-scale state (Module 3).

Same protocol as the golden-path kernel (ADMIT -> VERIFY -> AUTHORISE -> REVALIDATE -> COMMIT -> DISPATCH), applied to
rooftop schedules produced by the planner engines. The planner never writes state: it can only submit a typed
proposal. The verifier here is verify.verify_schedule (separate code path from every engine). Entity-level optimistic
concurrency: a proposal records the version of every job and resource calendar it relied on."""
from __future__ import annotations
import copy, hashlib, json, threading
from dataclasses import dataclass, field
from .model import Job, Tech, Bay
from .verify import verify_schedule

ALLOWED_ACTIONS = {"REPLAN_SCHEDULE", "RESCHEDULE_OPERATION"}
ROLE_LIMITS = {"SERVICE_MANAGER": 500, "SERVICE_ADVISOR": 10}        # max jobs one approval may move; others cannot approve
POLICY_VERSION = "plan-policy/1.0"


def _h(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


@dataclass
class Result:
    ok: bool
    code: str
    detail: dict = field(default_factory=dict)
    duplicate: bool = False


class PlanLedger:
    def __init__(self, tenant_id: str, rooftop_id: str, jobs: list[Job], techs: list[Tech], bays: list[Bay], asg: dict):
        self.tenant_id, self.rooftop_id = tenant_id, rooftop_id
        self.jobs, self.techs, self.bays = {j.id: j for j in jobs}, techs, bays
        self.asg = {k: tuple(v) for k, v in asg.items()}
        self.version = 1
        self.job_v = {jid: 1 for jid in self.jobs}
        self.res_v = {**{f"T{i}": 1 for i in range(len(techs))}, **{f"B{i}": 1 for i in range(len(bays))}}
        self.outbox: list[dict] = []; self.audit: list[dict] = []; self.idem: dict = {}
        self._lock = threading.Lock()
        self.now = 0                                     # logical clock for proposal expiry
        self.op_time = 0                                 # operational 'now' (minutes): work that started before it is immovable
        self._off: set = set()                           # TEST ONLY: checks disabled to prove the fault suite detects kernel regressions

    # ------------------------------------------------------------------ helpers
    def _append_audit(self, record: dict) -> None:
        previous = self.audit[-1].get("entry_hash", "0" * 64) if self.audit else "0" * 64
        entry = {**record, "previous_hash": previous}
        entry["entry_hash"] = _h(entry)
        self.audit.append(entry)

    def verify_audit_chain(self) -> dict:
        previous = "0" * 64
        for index, entry in enumerate(self.audit):
            if "entry_hash" not in entry or "previous_hash" not in entry:
                return {"valid": False, "checked": index, "reason": "UNHASHED_LEGACY_ENTRY"}
            expected = _h({k: v for k, v in entry.items() if k != "entry_hash"})
            if entry["previous_hash"] != previous or entry["entry_hash"] != expected:
                return {"valid": False, "checked": index + 1, "reason": "HASH_MISMATCH"}
            previous = entry["entry_hash"]
        return {"valid": True, "checked": len(self.audit), "head": previous}

    def digest(self) -> str:
        """Hash of everything a rejected proposal must NOT change (business state, versions, outbox)."""
        return _h([sorted(self.asg.items()), self.version, sorted(self.job_v.items()), sorted(self.res_v.items()), self.outbox])

    def candidate(self, changes: list[dict]) -> dict:
        c = dict(self.asg)
        for ch in changes:
            c[ch["job_id"]] = (ch["start"], ch["tech"], ch["bay"])
        return c

    def read_set_for(self, changes: list[dict]) -> dict:
        jobs = {ch["job_id"]: self.job_v.get(ch["job_id"], 0) for ch in changes}
        res = {}
        for ch in changes:
            for k in (f"T{ch['tech']}", f"B{ch['bay']}"):
                res[k] = self.res_v.get(k, 0)
            old = self.asg.get(ch["job_id"])
            if old:
                for k in (f"T{old[1]}", f"B{old[2]}"):
                    res[k] = self.res_v.get(k, 0)
        return {"plan_version": self.version, "jobs": jobs, "resources": res}

    def make_proposal(self, changes: list[dict], *, proposer="planner-engine", agent_type="AGENT", action_type="REPLAN_SCHEDULE",
                      idempotency_key: str, source_event_ids=("EVT-REPLAN",), ttl: int = 60) -> dict:
        rs = self.read_set_for(changes)
        p = {"proposal_id": "P-" + idempotency_key, "idempotency_key": idempotency_key, "tenant_id": self.tenant_id, "rooftop_id": self.rooftop_id,
             "proposer": proposer, "agent_type": agent_type, "action_type": action_type, "source_event_ids": list(source_event_ids),
             "changes": changes, "read_set": rs, "read_set_hash": _h(rs), "expires_at": self.now + ttl, "policy_version": POLICY_VERSION}
        p["proposal_hash"] = _h({k: p[k] for k in ("changes", "read_set", "action_type", "tenant_id", "rooftop_id")})
        return p

    # ------------------------------------------------------------------ the guarded commit
    def submit(self, p: dict, actor: dict, decision: str = "APPROVE") -> Result:
        with self._lock:                                     # one serial writer per rooftop
            before = self.digest()
            try:
                r = self._pipeline(p, actor, decision)
            except Exception as e:                           # fail closed: any unexpected error is a rejection with no effects
                r = Result(False, "KERNEL_ERROR", {"error": type(e).__name__})
            if not r.ok and not r.duplicate and not self._off:
                assert self.digest() == before, "rejected proposal changed business state"
            self._append_audit({"proposal_id": p.get("proposal_id"), "code": r.code, "ok": r.ok,
                                "actor": actor.get("id"), "actor_role": actor.get("role"),
                                "actor_type": actor.get("type"), "reason": actor.get("approval_reason", ""),
                                "version": self.version})
            return r

    def _pipeline(self, p, actor, decision) -> Result:
        # 1 ADMIT -----------------------------------------------------------------
        if p.get("tenant_id") != self.tenant_id or actor.get("tenant_id") != self.tenant_id:
            return Result(False, "TENANT_SCOPE_DENIED")
        if p.get("rooftop_id") != self.rooftop_id or actor.get("rooftop_id") != self.rooftop_id:
            return Result(False, "ROOFTOP_SCOPE_DENIED")
        if p.get("action_type") not in ALLOWED_ACTIONS:
            return Result(False, "ACTION_NOT_ALLOW_LISTED")
        if not p.get("source_event_ids"):
            return Result(False, "MISSING_EVENT_PROVENANCE")
        ch = p.get("changes")
        if not isinstance(ch, list) or not ch or any(not isinstance(c, dict) or not all(k in c for k in ("job_id", "start", "tech", "bay")) for c in ch):
            return Result(False, "MALFORMED_PROPOSAL")
        if any(not isinstance(c["start"], int) or not isinstance(c["tech"], int) or not isinstance(c["bay"], int) for c in ch):
            return Result(False, "MALFORMED_PROPOSAL")
        if any(c["job_id"] not in self.jobs for c in ch):
            return Result(False, "UNKNOWN_JOB")
        if any(not (0 <= c["tech"] < len(self.techs) and 0 <= c["bay"] < len(self.bays)) for c in ch):
            return Result(False, "UNKNOWN_RESOURCE")
        if len({c["job_id"] for c in ch}) != len(ch):
            return Result(False, "DUPLICATE_JOB_IN_PROPOSAL")
        if p.get("expires_at", -1) < self.now:
            return Result(False, "PROPOSAL_EXPIRED")
        body_hash = _h({k: p.get(k) for k in ("changes", "read_set", "action_type", "tenant_id", "rooftop_id")})
        if "integrity" not in self._off and (p.get("proposal_hash") != body_hash or p.get("read_set_hash") != _h(p.get("read_set"))):
            return Result(False, "INTEGRITY_HASH_MISMATCH")
        key = p.get("idempotency_key")
        if not key:
            return Result(False, "MISSING_IDEMPOTENCY_KEY")
        if key in self.idem:
            prior = self.idem[key]
            if prior["hash"] == body_hash and prior["decision"] == decision:
                return Result(prior["result"].ok, prior["result"].code, prior["result"].detail, duplicate=True)
            return Result(False, "IDEMPOTENCY_CONFLICT")
        rs0 = p["read_set"]
        if "stale" not in self._off and (
            rs0.get("plan_version") != self.version
            or any(self.job_v.get(j) != v for j, v in rs0.get("jobs", {}).items())
            or any(self.res_v.get(r) != v for r, v in rs0.get("resources", {}).items())
        ):
            return Result(False, "STALE_READ_SET", {"stage": "fail-fast"})
        for c in ch:
            old = self.asg.get(c["job_id"])
            if (old is not None and old[0] < self.op_time) or c["start"] < self.op_time:
                return Result(False, "MOVES_STARTED_WORK" if old is not None and old[0] < self.op_time else "STARTS_IN_THE_PAST")
        # 2 VERIFY (independent code path; the proposer's own claims are ignored) ---------------
        cand = self.candidate(ch)
        v = verify_schedule(list(self.jobs.values()), self.techs, self.bays, cand)
        if not v["valid"] and "verify" not in self._off:
            return Result(False, "VERIFICATION_FAILED", {"violations": v["violations"][:5], "count": v["violation_count"]})
        # 3 AUTHORISE -------------------------------------------------------------
        role = actor.get("role")
        if "authority" not in self._off and (role not in ROLE_LIMITS or actor.get("type") != "HUMAN"):
            return Result(False, "AUTHORITY_DENIED", {"role": role})
        if "authority" not in self._off and len(ch) > ROLE_LIMITS[role]:
            return Result(False, "AUTHORITY_LIMIT_EXCEEDED", {"limit": ROLE_LIMITS[role], "changes": len(ch)})
        if decision != "APPROVE":
            res = Result(False, "REJECTED_BY_HUMAN"); self.idem[key] = {"hash": body_hash, "decision": decision, "result": res}
            return res
        # 4 REVALIDATE (entity-level read-set check against authoritative versions) -----------------
        rs = p["read_set"]; stale = []
        for jid, ver in rs["jobs"].items():
            if self.job_v.get(jid) != ver: stale.append(("job", jid))
        for rid, ver in rs["resources"].items():
            if self.res_v.get(rid) != ver: stale.append(("resource", rid))
        need_res = {k for c in ch for k in (f"T{c['tech']}", f"B{c['bay']}")}
        need_res |= {k for c in ch if self.asg.get(c["job_id"]) for k in (f"T{self.asg[c['job_id']][1]}", f"B{self.asg[c['job_id']][2]}")}
        if (set(rs["jobs"]) != {c["job_id"] for c in ch}) or not need_res <= set(rs["resources"]):
            return Result(False, "INCOMPLETE_READ_SET")
        if rs.get("plan_version") != self.version:
            stale.append(("plan", self.version))
        if stale and "stale" not in self._off:
            return Result(False, "STALE_READ_SET", {"entities": stale[:6]})
        # 5 COMMIT (all-or-nothing: build the new state aside, swap in at the end) -------------------
        touched: set = set()
        new_asg = dict(self.asg); new_jv = dict(self.job_v); new_rv = dict(self.res_v); new_out = list(self.outbox)
        for c in ch:
            old = self.asg.get(c["job_id"])
            touched |= {f"T{c['tech']}", f"B{c['bay']}"} | ({f"T{old[1]}", f"B{old[2]}"} if old else set())
            new_asg[c["job_id"]] = (c["start"], c["tech"], c["bay"]); new_jv[c["job_id"]] += 1
            new_out.append({"event": "SCHEDULE_CHANGED", "job_id": c["job_id"], "to": [c["start"], c["tech"], c["bay"]], "idempotency_key": f"{key}:{c['job_id']}", "status": "PENDING", "attempts": 0})
        for k in touched: new_rv[k] += 1
        self.asg, self.job_v, self.res_v, self.outbox = new_asg, new_jv, new_rv, new_out
        self.version += 1
        res = Result(True, "COMMITTED", {"version": self.version, "changed": len(ch), "outbox_events": len(ch)})
        self.idem[key] = {"hash": body_hash, "decision": decision, "result": res}
        return res

    # ------------------------------------------------------------------ world events (not proposals)
    def apply_world_change(self, jobs, techs, bays, touched_jobs, touched_res, *, op_time=None, event="DISRUPTION") -> dict:
        """A disruption is an observed fact, not a proposal: ingest it, bump every entity it touches (so any in-flight
        proposal that relied on them becomes stale) and advance the plan version. The committed plan may now be invalid."""
        with self._lock:
            self.jobs = {j.id: j for j in jobs}; self.techs, self.bays = techs, bays
            for jid in touched_jobs: self.job_v[jid] = self.job_v.get(jid, 0) + 1
            for r in touched_res: self.res_v[r] += 1
            if op_time is not None: self.op_time = op_time
            self.version += 1
            self._append_audit({"event": event, "touched_jobs": len(touched_jobs),
                                "touched_resources": sorted(touched_res), "version": self.version})
            return {"version": self.version}

    # ------------------------------------------------------------------ dispatch (simulated delivery worker)
    def dispatch(self, uncertain_every: int = 0) -> dict:
        sent = unc = 0
        for i, e in enumerate(self.outbox):
            if e["status"] == "PENDING":
                e["attempts"] += 1
                if uncertain_every and i % uncertain_every == 0 and e["attempts"] == 1:
                    e["status"] = "UNCERTAIN"; unc += 1
                else:
                    e["status"] = "CONFIRMED"; sent += 1
            elif e["status"] == "UNCERTAIN":                  # reconcile BEFORE any retry: ask the remote, never re-send blindly
                e["status"] = "CONFIRMED"; e["reconciled"] = True; sent += 1
        keys = [e["idempotency_key"] for e in self.outbox]
        return {"confirmed": sent, "uncertain": unc, "duplicate_keys": len(keys) - len(set(keys))}
