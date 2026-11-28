from __future__ import annotations
from .model import Job, Tech, Bay, DAY, eligible_techs

def verify_schedule(jobs: list[Job], techs: list[Tech], bays: list[Bay], asg: dict) -> dict:
    """Independent checks, deliberately not using Timeline/Plan: eligibility (C1/C4), calendars incl. absences (C5),
    technician exclusivity (C6), bay exclusivity (C7), ready-time respect, no blocked job dispatched."""
    V = []
    byid = {j.id: j for j in jobs}
    per_t: dict[int, list] = {}; per_b: dict[int, list] = {}
    for jid, (a, ti, bi) in asg.items():
        j = byid.get(jid)
        if j is None: V.append(("UNKNOWN_JOB", jid)); continue
        t, b = techs[ti], bays[bi]
        e = a + j.dur
        if j.blocked: V.append(("BLOCKED_JOB_DISPATCHED", jid))
        if a < j.ready: V.append(("STARTS_BEFORE_READY", jid))
        if not j.tech_req <= t.offers: V.append(("C1_TECH_NOT_QUALIFIED", jid))
        if not (j.equip_req <= b.offers and j.lift <= b.lift and j.dur <= b.max_dur): V.append(("C4_BAY_INCAPABLE", jid))
        for res, kind in ((t, "C5_TECH_SHIFT"), (b, "C5_BAY_HOURS")):
            k, m = divmod(a, DAY)
            if m < res.start or m + j.dur > res.end: V.append((kind, jid))
            for x, y in res.blocks:
                if a < y and e > x: V.append((kind.replace("SHIFT", "ABSENCE").replace("HOURS", "OUTAGE"), jid))
        per_t.setdefault(ti, []).append((a, e, jid)); per_b.setdefault(bi, []).append((a, e, jid))
    for code, groups in (("C6_TECH_DOUBLE_BOOKED", per_t), ("C7_BAY_DOUBLE_BOOKED", per_b)):
        for g in groups.values():
            g.sort()
            for (a1, e1, i1), (a2, e2, i2) in zip(g, g[1:]):
                if a2 < e1: V.append((code, f"{i1}|{i2}"))
    return {"valid": not V, "violations": V[:20], "violation_count": len(V), "checked": len(asg)}
