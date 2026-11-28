"""PRAVEX-E: the engine ensemble.
A  promise-first EDD with gap-filling  - fast, always-feasible incumbent, places the leftovers
B  ejection-chain repair               - cheap local trades, priority-aware
C  exact per-day on-time selection     - CP-SAT, seeded by A, never worse than A
V  independent verifier                - gate; falls back to the last verified plan
Each engine covers another's weakness: A is myopic, C is slow/unscalable, B is local, V trusts none of them."""
from __future__ import annotations
import time
from .model import Job, Tech, Bay, DAY
from .dispatch import Plan, schedule
from .verify import verify_schedule
from .repair import repair, value, set_bias
from . import selection


def _on_value(plan: Plan, jobs) -> float:
    return sum(value(j) for j in jobs if j.id in plan.asg and plan.asg[j.id][0] + j.dur <= j.promise)


def _prebooked(techs, bays, frozen):
    p = Plan(techs, bays)
    for j, slot in frozen:
        p.place(j, slot)
    return p


def plan_ensemble(jobs: list[Job], techs: list[Tech], bays: list[Bay], *, use_cpsat: bool = True, time_per_day: float = 3.0,
                  bias: float = 0.3, workers: int = 1, max_extra_days: int = 6, frozen=(), warm: dict | None = None) -> dict:
    """`frozen` = [(Job, (start, tech_idx, bay_idx))] already-started work that must not move (used by recovery)."""
    t0 = time.perf_counter(); set_bias(bias); log = {}
    A = schedule(jobs, techs, bays, "EDD", promise_first=True, max_extra_days=max_extra_days, plan=_prebooked(techs, bays, frozen))
    allj = list(jobs) + [j for j, _ in frozen]
    log["A_on_time_value"] = _on_value(A, allj)
    best = A
    if use_cpsat:
        try:
            import ortools  # noqa: F401
            hint = dict(A.asg)
            if warm:                       # e.g. the minimally-patched plan: a better CP-SAT starting point than A
                hint.update(warm)
            todo = [j for j in jobs if not j.blocked]
            days = sorted({j.day for j in todo})
            P = _prebooked(techs, bays, frozen); st = []
            for d in days:
                dj = [j for j in todo if j.day == d]
                r = selection.solve_day(P, dj, hint, time_limit=time_per_day, workers=workers)
                for jid, slot in r["sel"].items():
                    P.place(next(j for j in dj if j.id == jid), slot)
                st.append({"day": d, "status": r["status"], "n": r["n"], "selected": len(r["sel"]), "s": r.get("seconds", 0)})
            # leftovers: promise-first second pass into gaps of what is already booked
            horizon = (max(days) + max_extra_days + 1) * DAY
            rest = sorted((j for j in todo if j.id not in P.asg), key=lambda j: (j.promise, j.id))
            for j in rest:
                slot = P.best_slot(j, limit=horizon)
                if slot is not None: P.place(j, slot)
            log["C_days"] = st
            if _on_value(P, allj) >= _on_value(A, allj) and verify_schedule(allj, techs, bays, P.asg)["valid"]:
                best = P; log["chosen"] = "A+C"
            else:
                log["chosen"] = "A (C rejected)"
        except ImportError:
            log["chosen"] = "A (no ortools)"
    else:
        log["chosen"] = "A"
    log["B_repair"] = repair(best, jobs)
    v = verify_schedule(allj, techs, bays, best.asg)
    if not v["valid"]:                      # last line of defence: never return an unverified plan
        best = A; v = verify_schedule(allj, techs, bays, A.asg); log["fallback_to_A"] = True
    log["verified"] = v["valid"]; log["seconds"] = round(time.perf_counter() - t0, 2)
    return {"plan": best, "verification": v, "log": log}
