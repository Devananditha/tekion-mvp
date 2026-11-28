"""Module 3 (ASSURE) - fault-injection suite for the Promise Kernel at planner scale.
Every trial starts from a *valid* planner-style proposal, injects exactly one fault, and checks (a) it is rejected,
(b) business state, versions and outbox are byte-identical afterwards, (c) the rejection code is the expected one.
Valid proposals are also submitted to measure false rejections."""
from __future__ import annotations
import copy, math, random, threading
from dataclasses import replace
from .model import Job, DAY
from .dispatch import Plan, schedule
from .ledger import PlanLedger, _h
from .workload import make_workload

HUMAN = {"id": "mgr-1", "type": "HUMAN", "role": "SERVICE_MANAGER", "tenant_id": "tenant-demo", "rooftop_id": "roof-demo"}


def wilson_lower(k: int, n: int, z: float = 1.96) -> float:
    if n == 0: return 0.0
    p = k / n
    return round(100 * (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n), 2)


def build_ledger(seed: int = 5, n_orders: int = 400):
    jobs, techs, bays, meta = make_workload(seed, n_orders, 0.8, "typical", disruptions=False)
    plan = schedule(jobs, techs, bays, "EDD", promise_first=True)
    # a few not-ready jobs (parts missing) and one planned outage window on an idle bay slot, so those fault types are testable
    rng = random.Random(seed)
    unplaced = [j for j in jobs if j.id not in plan.asg]
    for j in rng.sample([j for j in jobs if j.id in plan.asg], 6):
        plan.remove(j); j.blocked = True; unplaced.append(j)
    busy = {(plan.asg[k][2], plan.asg[k][0]) for k in plan.asg}
    for bi in (3, 5):
        for d in range(2, 8):
            a, b = d * DAY + 13 * 60, d * DAY + 14 * 60
            if not plan.bt[bi].overlapping(a, b):
                bays[bi].blocks.append((a, b)); plan.bt[bi].book(a, b, -1); break
    for ti in (2, 4):
        for d in range(2, 8):
            a, b = d * DAY + 13 * 60, d * DAY + 14 * 60
            if not plan.tt[ti].overlapping(a, b):
                techs[ti].blocks.append((a, b)); plan.tt[ti].book(a, b, -1); break
    return PlanLedger("tenant-demo", "roof-demo", jobs, techs, bays, plan.asg)


def _plan_of(L: PlanLedger) -> Plan:
    p = Plan(L.techs, L.bays)
    for jid, slot in L.asg.items():
        p.place(L.jobs[jid], slot)
    return p


def valid_move(L: PlanLedger, rng: random.Random, exclude_jobs=(), tries: int = 60):
    plan = _plan_of(L)
    ids = sorted(k for k in L.asg if k not in exclude_jobs)
    for _ in range(tries):
        jid = rng.choice(ids); j = L.jobs[jid]; old = L.asg[jid]
        plan.remove(j)
        s = plan.best_slot(replace(j), ready=old[0] + rng.choice([15, 30, 60, 120]), limit=old[0] + 3 * DAY)
        if s and s != old:
            return {"job_id": jid, "start": s[0], "tech": s[1], "bay": s[2]}
        plan.place(j, old)
    raise RuntimeError("no valid move found")


class Harness:
    def __init__(self, seed=5):
        self.L = build_ledger(seed); self.rng = random.Random(seed); self.k = 0
    def key(self):
        self.k += 1; return f"K{self.k:06d}"
    def prop(self, ch, **kw):
        return self.L.make_proposal(ch if isinstance(ch, list) else [ch], idempotency_key=self.key(), **kw)
    def fresh(self, **kw):
        return self.prop(valid_move(self.L, self.rng), **kw)
    def retag(self, p):
        """Re-seal hashes after a deliberate tampering that is NOT meant to be caught by the integrity check."""
        p["read_set_hash"] = _h(p["read_set"])
        p["proposal_hash"] = _h({k: p[k] for k in ("changes", "read_set", "action_type", "tenant_id", "rooftop_id")}); return p


def _commit_other(H: Harness, same: str, p: dict):
    """Commit a different, valid proposal that bumps the entity the stale proposal relied on."""
    L = H.L; ch = p["changes"][0]; old = L.asg[ch["job_id"]]
    plan = _plan_of(L)
    if same == "job":
        j = L.jobs[ch["job_id"]]; plan.remove(j)
        s = plan.best_slot(j, ready=old[0] + 45, limit=old[0] + 3 * DAY)
        if not s or s == old or s == (ch["start"], ch["tech"], ch["bay"]): return False
        q = H.prop({"job_id": j.id, "start": s[0], "tech": s[1], "bay": s[2]})
    else:
        target_bay = ch["bay"]
        others = [k for k, v in L.asg.items() if v[2] == target_bay and k != ch["job_id"]]
        if not others: return False
        for k in H.rng.sample(others, min(8, len(others))):
            try:
                q = H.prop(valid_move(L, random.Random(H.rng.random()), exclude_jobs=[x for x in L.asg if x != k]))
            except RuntimeError:
                continue
            if q["changes"][0]["job_id"] == k: break
        else:
            return False
    return L.submit(q, HUMAN).ok


def _find_job(L, pred):
    for jid in sorted(L.asg):
        if pred(L.jobs[jid]): return L.jobs[jid]
    return None


def fault_cases(H: Harness):
    L = H.L; rng = H.rng
    def tamper_changes():
        p = H.fresh(); p["changes"][0]["start"] += 30; return p, HUMAN
    def wrong_skill():
        for _ in range(80):
            p = H.fresh(); j = L.jobs[p["changes"][0]["job_id"]]
            bad = [i for i, t in enumerate(L.techs) if not j.tech_req <= t.offers]
            if bad:
                old = L.asg[j.id]; p["changes"][0].update(start=old[0], tech=rng.choice(bad), bay=old[2]); return H.retag(_with_rs(H, p)), HUMAN
        return None
    def bay_incapable():
        for _ in range(80):
            p = H.fresh(); j = L.jobs[p["changes"][0]["job_id"]]
            bad = [i for i, b in enumerate(L.bays) if not (j.equip_req <= b.offers and j.lift <= b.lift and j.dur <= b.max_dur)]
            if bad:
                old = L.asg[j.id]; p["changes"][0].update(start=old[0], tech=old[1], bay=rng.choice(bad)); return H.retag(_with_rs(H, p)), HUMAN
        return None
    def off_shift():
        p = H.fresh(); ch = p["changes"][0]; ch["start"] = (ch["start"] // DAY) * DAY + 3 * 60; return H.retag(_with_rs(H, p)), HUMAN
    def in_absence():
        res = [(i, a, b) for i, t in enumerate(L.techs) for a, b in t.blocks]
        if not res: return None
        i, a, b = rng.choice(res); j = _find_job(L, lambda j: j.dur <= 60 and j.tech_req <= L.techs[i].offers) or _find_job(L, lambda j: j.tech_req <= L.techs[i].offers)
        p = H.fresh(); ch = p["changes"][0]; j = L.jobs[ch["job_id"]]
        if not j.tech_req <= L.techs[i].offers: return None
        ch.update(start=a, tech=i); return H.retag(_with_rs(H, p)), HUMAN
    def in_outage():
        res = [(i, a, b) for i, t in enumerate(L.bays) for a, b in t.blocks]
        if not res: return None
        i, a, b = rng.choice(res); p = H.fresh(); ch = p["changes"][0]; j = L.jobs[ch["job_id"]]
        bb = L.bays[i]
        if not (j.equip_req <= bb.offers and j.lift <= bb.lift and j.dur <= bb.max_dur): return None
        ch.update(start=a, bay=i); return H.retag(_with_rs(H, p)), HUMAN
    def tech_double():
        p = H.fresh(); ch = p["changes"][0]
        other = [k for k, v in L.asg.items() if k != ch["job_id"] and L.jobs[ch["job_id"]].tech_req <= L.techs[v[1]].offers]
        k = rng.choice(other); v = L.asg[k]; ch.update(start=v[0], tech=v[1]); return H.retag(_with_rs(H, p)), HUMAN
    def bay_double():
        for _ in range(60):
            p = H.fresh(); ch = p["changes"][0]; j = L.jobs[ch["job_id"]]
            other = [k for k, v in L.asg.items() if k != j.id and j.equip_req <= L.bays[v[2]].offers and j.lift <= L.bays[v[2]].lift and j.dur <= L.bays[v[2]].max_dur]
            if other:
                k = rng.choice(other); v = L.asg[k]; ch.update(start=v[0], bay=v[2]); return H.retag(_with_rs(H, p)), HUMAN
        return None
    def before_ready():
        for _ in range(60):
            p = H.fresh(); ch = p["changes"][0]; j = L.jobs[ch["job_id"]]
            if j.ready > 0:
                ch["start"] = j.ready - 1440; return H.retag(_with_rs(H, p)), HUMAN
        return None
    def blocked_job():
        bl = [j for j in L.jobs.values() if j.blocked]; j = rng.choice(bl)
        base = valid_move(L, rng); p = H.prop({"job_id": j.id, "start": base["start"], "tech": base["tech"], "bay": base["bay"]}); return p, HUMAN
    def ok(f): return f
    cases = {
        "STALE_JOB_VERSION": ("STALE_READ_SET", None), "STALE_RESOURCE_VERSION": ("STALE_READ_SET", None),
        "EXPIRED_PROPOSAL": ("PROPOSAL_EXPIRED", lambda: (_set(H.fresh(), expires_at=-1), HUMAN)),
        "CROSS_TENANT_PROPOSAL": ("TENANT_SCOPE_DENIED", lambda: (_set(H.fresh(), tenant_id="tenant-evil"), HUMAN)),
        "CROSS_ROOFTOP_PROPOSAL": ("ROOFTOP_SCOPE_DENIED", lambda: (_set(H.fresh(), rooftop_id="roof-other"), HUMAN)),
        "NON_ALLOWLISTED_ACTION": ("ACTION_NOT_ALLOW_LISTED", lambda: (_set(H.fresh(), action_type="DELETE_ALL_SCHEDULES"), HUMAN)),
        "MISSING_PROVENANCE": ("MISSING_EVENT_PROVENANCE", lambda: (_set(H.fresh(), source_event_ids=[]), HUMAN)),
        "TAMPERED_PAYLOAD": ("INTEGRITY_HASH_MISMATCH", tamper_changes),
        "UNKNOWN_JOB": ("UNKNOWN_JOB", lambda: (H.retag(_chg(H.fresh(), job_id="RO-999999")), HUMAN)),
        "TECH_NOT_QUALIFIED_C1": ("VERIFICATION_FAILED", wrong_skill), "BAY_INCAPABLE_C4": ("VERIFICATION_FAILED", bay_incapable),
        "OUTSIDE_SHIFT_C5": ("VERIFICATION_FAILED", off_shift), "DURING_ABSENCE_C5": ("VERIFICATION_FAILED", in_absence),
        "DURING_BAY_OUTAGE_C5": ("VERIFICATION_FAILED", in_outage), "TECH_DOUBLE_BOOKED_C6": ("VERIFICATION_FAILED", tech_double),
        "BAY_DOUBLE_BOOKED_C7": ("VERIFICATION_FAILED", bay_double), "STARTS_BEFORE_READY": ("VERIFICATION_FAILED", before_ready),
        "BLOCKED_JOB_DISPATCHED": ("VERIFICATION_FAILED", blocked_job),
        "AGENT_SELF_APPROVAL": ("AUTHORITY_DENIED", lambda: (H.fresh(), {**HUMAN, "type": "AGENT", "role": "AGENT"})),
        "VIEWER_ROLE_APPROVAL": ("AUTHORITY_DENIED", lambda: (H.fresh(), {**HUMAN, "role": "VIEWER"})),
        "SOLVER_CLAIMS_VALID_BUT_IS_NOT": ("VERIFICATION_FAILED", lambda: _lying_solver(H, tech_double)),
        "SMALL_INCOMPLETE_READ_SET": ("INCOMPLETE_READ_SET", lambda: (H.retag(_drop_rs(H.fresh())), HUMAN)),
    }
    return cases


def _set(p, **kw):
    p.update(kw); return p
def _chg(p, **kw):
    p["changes"][0].update(kw); return p
def _drop_rs(p):
    p["read_set"]["resources"] = {}; return p
def _with_rs(H, p):
    """Recompute the read-set for the (tampered) changes so only the INTENDED fault remains."""
    p["read_set"] = H.L.read_set_for(p["changes"]); return p
def _lying_solver(H, mk):
    r = mk()
    if r is None: return None
    p, a = r; p["verification_result"] = {"verdict": "PASS", "verifier": "solver-internal"}; return p, a


def run_fault_injection(trials_per_fault: int = 40, valid_trials: int = 200, seed: int = 5, contention_rounds: int = 40, disable: tuple = ()) -> dict:
    H = Harness(seed); L = H.L; L._off = set(disable); out = {"faults": {}, "seed": seed}
    cases = fault_cases(H)
    tot_n = tot_caught = tot_leaks = tot_codematch = 0
    # ---- valid proposals: false-rejection rate
    v_ok = 0; v_codes = {}
    for _ in range(valid_trials):
        r = L.submit(H.fresh(), HUMAN)
        v_ok += r.ok; v_codes[r.code] = v_codes.get(r.code, 0) + 1
    out["valid"] = {"submitted": valid_trials, "committed": v_ok, "false_rejections": valid_trials - v_ok, "codes": v_codes}
    # ---- faults
    for name, (code, mk) in cases.items():
        n = caught = leak = match = 0; codes = {}
        for _ in range(trials_per_fault):
            if name.startswith("STALE"):
                p = H.fresh(); actor = HUMAN
                if not _commit_other(H, "job" if name == "STALE_JOB_VERSION" else "resource", p): continue
            else:
                got = None
                for _try in range(20):
                    got = mk()
                    if got: break
                if not got: continue
                p, actor = got
            d0, ob0, v0 = L.digest(), len(L.outbox), L.version
            r = L.submit(p, actor); n += 1
            rejected = not r.ok
            leaked = (L.digest() != d0) or len(L.outbox) != ob0 or L.version != v0
            caught += rejected; leak += leaked; match += (r.code == code); codes[r.code] = codes.get(r.code, 0) + 1
        out["faults"][name] = {"trials": n, "rejected": caught, "side_effect_leaks": leak, "expected_code": code, "expected_code_matches": match, "observed_codes": codes}
        tot_n += n; tot_caught += caught; tot_leaks += leak; tot_codematch += match
    # ---- idempotent replay (same key, same body) and conflict (same key, different body)
    dup_n = dup_ok = 0
    for _ in range(trials_per_fault):
        p = H.fresh(); r1 = L.submit(p, HUMAN); ob = len(L.outbox); v = L.version; r2 = L.submit(p, HUMAN)
        dup_n += 1; dup_ok += (r1.ok and r2.duplicate and len(L.outbox) == ob and L.version == v)
    cf_n = cf_ok = 0
    for _ in range(trials_per_fault):
        p = H.fresh(); L.submit(p, HUMAN); q = H.fresh(); q["idempotency_key"] = p["idempotency_key"]; q["proposal_id"] = p["proposal_id"]
        d0 = L.digest(); r = L.submit(q, HUMAN); cf_n += 1; cf_ok += (not r.ok and r.code == "IDEMPOTENCY_CONFLICT" and L.digest() == d0)
    out["idempotency"] = {"replay_trials": dup_n, "replay_no_duplicate_effect": dup_ok, "conflict_trials": cf_n, "conflict_rejected": cf_ok}
    # ---- contention: k valid proposals from the SAME snapshot touching the same job; exactly one may commit
    wins = []; stale_rej = 0; rounds = 0
    for _ in range(contention_rounds):
        k = rng_k = H.rng.choice([2, 3, 4, 6])
        base_job = H.rng.choice(sorted(L.asg)); j = L.jobs[base_job]; plan = _plan_of(L); old = L.asg[base_job]; plan.remove(j)
        props = []
        for off in (30, 60, 90, 120, 150, 180):
            s = plan.best_slot(j, ready=old[0] + off, limit=old[0] + 3 * DAY)
            if s and s != old and all((s[0], s[1], s[2]) != (x["changes"][0]["start"], x["changes"][0]["tech"], x["changes"][0]["bay"]) for x in props):
                props.append(H.prop({"job_id": j.id, "start": s[0], "tech": s[1], "bay": s[2]}))
            if len(props) == k: break
        if len(props) < 2: continue
        res = [None] * len(props); bar = threading.Barrier(len(props))
        def worker(i):
            bar.wait(); res[i] = L.submit(props[i], HUMAN)
        ts = [threading.Thread(target=worker, args=(i,)) for i in range(len(props))]
        [t.start() for t in ts]; [t.join() for t in ts]
        rounds += 1; wins.append(sum(1 for r in res if r.ok)); stale_rej += sum(1 for r in res if not r.ok and r.code in ("STALE_READ_SET", "VERIFICATION_FAILED"))
    out["contention"] = {"rounds": rounds, "rounds_with_exactly_one_commit": sum(1 for w in wins if w == 1), "max_commits_in_a_round": max(wins) if wins else 0}
    # ---- outbox: no duplicates; UNCERTAIN reconciled before retry
    d = L.dispatch(uncertain_every=5); d2 = L.dispatch()
    out["outbox"] = {"events": len(L.outbox), "duplicate_idempotency_keys": d["duplicate_keys"] + d2["duplicate_keys"],
                     "all_confirmed": all(e["status"] == "CONFIRMED" for e in L.outbox), "reconciled_after_uncertain": sum(1 for e in L.outbox if e.get("reconciled"))}
    # ---- final integrity: the committed schedule is still valid after every accepted proposal
    from .verify import verify_schedule
    fv = verify_schedule(list(L.jobs.values()), L.techs, L.bays, L.asg)
    out["final_schedule_verified"] = fv["valid"]; out["final_violations"] = fv["violation_count"]
    out["summary"] = {"fault_trials": tot_n, "faults_rejected": tot_caught, "detection_rate_pct": round(100 * tot_caught / max(1, tot_n), 2),
                      "detection_wilson95_lower_pct": wilson_lower(tot_caught, tot_n), "side_effect_leaks": tot_leaks,
                      "expected_code_match_pct": round(100 * tot_codematch / max(1, tot_n), 2),
                      "false_rejection_rate_pct": round(100 * (valid_trials - v_ok) / valid_trials, 2), "valid_commit_rate_pct": round(100 * v_ok / valid_trials, 2),
                      "fault_types": len(out["faults"]), "committed_versions": L.version}
    return out


def mutation_check(trials_per_fault: int = 12) -> dict:
    """Disable one kernel check at a time; the suite must notice (detection < 100% or a side-effect leak)."""
    out = {}
    for m in ("stale", "verify", "authority", "integrity"):
        r = run_fault_injection(trials_per_fault, 30, contention_rounds=8, disable=(m,))
        s = r["summary"]
        out[m] = {"detection_rate_pct": s["detection_rate_pct"], "leaks": s["side_effect_leaks"], "caught_by_suite": s["detection_rate_pct"] < 100 or s["side_effect_leaks"] > 0
                  or r["contention"]["max_commits_in_a_round"] > 1}
    return out
