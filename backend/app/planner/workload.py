from __future__ import annotations
import hashlib, math, random
from .model import Job, Tech, Bay, PRIORITY_W, DAY, finalize_flex

# Every distribution below is an ASSUMPTION unless stated (see data/sources.yaml and guide). Nothing is dealer-observed.
RO_TYPES = [  # name, share, durations, duration weights, tech skills, bay equipment, lift
    ("periodic_service", .55, (60, 90, 120), (.30, .45, .25), ("general",), (), 3000),
    ("running_repair",   .20, (60, 90, 120, 180), (.30, .35, .25, .10), ("general",), (), 3000),
    ("brake_suspension", .10, (60, 90, 150), (.40, .40, .20), ("general", "brakes_susp"), (), 3000),
    ("electrical_diag",  .08, (45, 90, 150), (.40, .40, .20), ("general", "electrical"), (), 3000),
    ("tyre_alignment",   .04, (30, 45, 75), (.40, .40, .20), ("align",), ("align",), 3000),
    ("heavy_awd",        .03, (120, 180, 240), (.30, .40, .30), ("heavy",), ("heavy",), 4500),
]
SLACK_PROFILES = {  # probabilities: [0,15), [15,60), [60,180), end-of-day / next-morning
    "tight":   (.25, .40, .25, .10),
    "typical": (.10, .30, .30, .30),
    "lenient": (.05, .15, .30, .50),
}
LEGACY_OFFSETS = (-90, -60, -30, -15, 0, 15, 30, 60, 90, 120)   # v1 generator: 40% of promises impossible at arrival


def make_resources(n_tech=20, n_bay=12, seed=0):
    """Rooftop composition anchored to the Stage-3 brief (mostly general bays; 3 specialist bays + 1 express)."""
    techs = []
    for i in range(n_tech):
        offers = {"general"}
        if i % 5 in (0, 1, 2) or i < 12: offers.add("brakes_susp")
        if i % 3 == 0: offers.add("electrical")
        if i in (3, 11): offers.add("cert:hv")
        if i % 5 == 4: offers.add("align")
        if i in (6, 15): offers.add("heavy")
        s, e = ((480, 1020) if i % 2 == 0 else (570, 1110)) if i % 5 else (480, 1140)
        techs.append(Tech(f"T{i+1:02d}", frozenset(offers), s, e))
    bays = []
    n_general = max(1, n_bay - 4)
    for i in range(n_bay):
        if i < n_general: bays.append(Bay(f"B{i+1:02d}", frozenset({"general"}), 3000))
        elif i == n_general: bays.append(Bay(f"B{i+1:02d}-X", frozenset({"general"}), 3000, max_dur=60))          # express
        elif i == n_general + 1: bays.append(Bay(f"B{i+1:02d}-ALN", frozenset({"general", "align"}), 3000))
        elif i == n_general + 2: bays.append(Bay(f"B{i+1:02d}-HV", frozenset({"general", "hv", "electrical"}), 3000))
        else: bays.append(Bay(f"B{i+1:02d}-HVY", frozenset({"general", "heavy"}), 5000))
    finalize_flex(techs, bays)
    return techs, bays


def _first_start(ready, dur, lo=480, hi=1140):
    k, m = divmod(ready, DAY)
    if m < lo: return k * DAY + lo
    if m + dur > hi: return (k + 1) * DAY + lo
    return ready


def make_workload(seed: int, n_orders: int = 1500, rho: float = 0.8, slack: str = "typical", n_tech: int = 20, n_bay: int = 12,
                  disruptions: bool = True, prio=(.10, .25, .65)):
    rng = random.Random(seed)
    techs, bays = make_resources(n_tech, n_bay)
    mean_dur = sum(sh * sum(d * w for d, w in zip(ds, ws)) for _, sh, ds, ws, *_ in RO_TYPES)
    lam = rho * sum(b.end - b.start for b in bays) / mean_dur
    days, jobs, n = 0, [], 0
    types = [t for t in RO_TYPES]; shares = [t[1] for t in RO_TYPES]
    while n < n_orders:
        k = max(1, round(rng.gauss(lam, math.sqrt(lam))))
        for _ in range(k):
            if n >= n_orders: break
            name, _, ds, ws, skills, equip, lift = rng.choices(types, shares)[0]
            dur = rng.choices(ds, ws)[0]
            tr = set(skills); er = set(equip)
            if name == "electrical_diag" and rng.random() < .15: tr.add("cert:hv"); er.add("hv")
            u = rng.random()
            minute = (min(690, max(480, rng.gauss(540, 45))) if u < .55 else rng.uniform(690, 900) if u < .85 else rng.uniform(900, 1020))
            ready = days * DAY + int(minute)
            base = _first_start(ready, dur)
            tags = []
            if slack == "legacy":
                promise = max(ready, base + dur + rng.choice(LEGACY_OFFSETS))
            else:
                p = rng.random(); c = SLACK_PROFILES[slack]
                if p < c[0]: s = rng.randint(0, 14)
                elif p < c[0] + c[1]: s = rng.randint(15, 59)
                elif p < c[0] + c[1] + c[2]: s = rng.randint(60, 179)
                else:
                    eod = (base // DAY) * DAY + 1050
                    s = eod - (base + dur) if eod - (base + dur) >= 15 else (base // DAY + 1) * DAY + 660 - (base + dur)
                promise = base + dur + s
            if disruptions:
                r = rng.random()
                if r < .035:
                    ready += int(min(2880, max(60, rng.lognormvariate(math.log(180), .9)))); tags.append("PARTS_STALL")
                elif r < .085:
                    ready += rng.randint(30, 120); tags.append("APPROVAL_WAIT")
            pr = rng.choices(("CRITICAL", "HIGH", "NORMAL"), prio)[0]
            n += 1
            jobs.append(Job(f"RO-{n:06d}", ready, dur, promise, PRIORITY_W[pr], frozenset(tr), frozenset(er), lift, days, False, tuple(tags), dur))
        days += 1
    if disruptions:
        for d in range(days):
            for t in techs:
                if rng.random() < 1 / 15: t.blocks.append((d * DAY, (d + 1) * DAY))
            for b in bays:
                if rng.random() < 1 / 40:
                    a = d * DAY + rng.randint(480, 840); b.blocks.append((a, a + rng.randint(120, 360)))
    h = hashlib.sha256(repr([(j.id, j.ready, j.dur, j.promise, j.w, sorted(j.tech_req), sorted(j.equip_req)) for j in jobs]).encode()).hexdigest()
    meta = {"seed": seed, "orders": len(jobs), "days": days, "rho": rho, "slack_profile": slack, "lambda_per_day": round(lam, 1),
            "mean_dur_min": round(mean_dur, 1), "dataset_sha256": h, "evidence": "SYNTHETIC / ASSUMPTION — not dealer observations"}
    return jobs, techs, bays, meta
