"""Tekion-scale tests: a busy day for 3,000 rooftops, sized from real dealer days.

Tekion reports 3,000+ dealerships on its platform. A busy day at the real VW dealer (above-median days of
its 2005-2013 history) is about 70-320 vehicles, so 3,000 busy rooftops hold roughly 600,000 jobs at once.

  seed   : write that many real-shaped, disrupted rooftops into PostgreSQL, grouped into dealer groups of 25
           (each group is a tenant and a Promise Network), and record database size and row counts.
  probe  : through the real API, for a sample of rooftops: every manager screen, a network quote, a
           recovery and its approval. Run once on a small database and again after seeding, to show
           whether latency depends on how much data the platform holds.
  fleet  : peak-hour planning load: N busy real-shaped rooftops planned end to end (planner + baselines +
           Promise Confidence + verifier + independent oracle) on W worker processes; gives recoveries per
           hour per core and the cores needed for the peak hour of a 3,000-rooftop busy day.

  PYTHONPATH=backend:. python benchmarks/tekion_scale.py --part seed --rooftops 3000
  PYTHONPATH=backend:. python benchmarks/tekion_scale.py --part probe --label large --base-url http://127.0.0.1:8011
  PYTHONPATH=backend:. python benchmarks/tekion_scale.py --part fleet --rooftops 1000 --workers 2
Results: docs/tekion_scale_results.json
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

OUT = ROOT / "docs" / "tekion_scale_results.json"
EXT = ROOT / "data" / "external" / "SampleCarServiceData" / "Sample Volkswagen Service Data English.csv"
PG_APP = os.getenv("PRAVEX_DATABASE_URL", "postgresql+psycopg://pravex_app:pravex_app_dev@localhost:5432/pravex")
GROUP = 25
PEAK_HOUR_SHARE = 0.15  # share of a day's recoveries in its busiest hour
RECOVERIES_PER_ROOFTOP_DAY = 6  # disruptions that need a re-plan on a busy day (planning assumption)


def _busy_days() -> tuple[dict, list]:
    from pravex.adapters.public_dealer_data import by_day, load_visits

    days = by_day(load_visits(EXT))
    sizes = sorted(len(v) for v in days.values())
    median = sizes[len(sizes) // 2]
    busy = sorted(d for d, v in days.items() if d.weekday() < 6 and median <= len(v) <= 320)
    return days, busy


def _rooftop(i: int, days: dict, busy: list, tag: str):
    from pravex.adapters.public_dealer_data import day_snapshot
    from pravex.sim.generator import generate_scenario

    rng = random.Random(i)
    d = rng.choice(busy)
    tenant, roof = f"tenant-{tag}-{i // GROUP:03d}", f"roof-{tag}-{i:05d}"
    morning = day_snapshot(d, days[d], seed=50_000 + i, tenant_id=tenant).model_copy(update={"rooftop_id": roof})
    sc = generate_scenario(50_000 + i, "metro", tenant_id=tenant, rooftop_id=roof, morning=morning)
    return sc.snapshot, d


def _seed_chunk(args: tuple[int, int, str]) -> dict:
    lo, hi, tag = args
    from pravex.domain.models import AutonomyLevel
    from pravex.kernel.commit import PromiseKernel
    from pravex.policy.rules import PolicyEngine
    from pravex.state.db import Database
    from pravex.state.read import ReadRepository

    db = Database(PG_APP, pool_min=1, pool_max=2)
    kernel = PromiseKernel(db=db, read_repo=ReadRepository(db), policy=PolicyEngine(autonomy_level=AutonomyLevel.A1))
    days, busy = _busy_days()
    jobs = ros = 0
    t0 = time.perf_counter()
    for i in range(lo, hi):
        snap, _ = _rooftop(i, days, busy, tag)
        kernel.seed_rooftop(snap)
        rng = random.Random(i)
        kernel.set_group_membership(
            snap.tenant_id,
            snap.rooftop_id,
            group_id=snap.tenant_id[:48],
            display_name=f"Store {i % GROUP + 1}",
            lat=12.85 + rng.random() * 0.25,
            lon=77.45 + rng.random() * 0.3,
        )
        jobs += len(snap.operations)
        ros += len(snap.repair_orders)
    db.close()
    return {"rooftops": hi - lo, "jobs": jobs, "ros": ros, "seconds": time.perf_counter() - t0}


def seed(n: int, workers: int, tag: str) -> dict:
    chunks = [(k, min(n, k + 50), tag) for k in range(0, n, 50)]
    t0 = time.perf_counter()
    done = {"rooftops": 0, "jobs": 0, "ros": 0}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for r in ex.map(_seed_chunk, chunks):
            for k in done:
                done[k] += r[k]
            print(f"seeded {done['rooftops']}/{n} rooftops, {done['jobs']:,} jobs ({time.perf_counter() - t0:.0f}s)", flush=True)
    return done | {"seconds": round(time.perf_counter() - t0), "database": db_stats()}


def db_stats() -> dict:
    import psycopg

    owner = os.getenv("PRAVEX_MIGRATION_DATABASE_URL", "postgresql://pravex:pravex_dev_secret@localhost:5432/pravex").replace("+psycopg", "")
    with psycopg.connect(owner) as c, c.cursor() as cur:
        cur.execute(
            "SELECT pg_database_size('pravex'), (SELECT count(*) FROM rooftop_meta), (SELECT count(*) FROM operation), "
            "(SELECT count(*) FROM repair_order), (SELECT count(*) FROM audit_log), (SELECT count(*) FROM dealer_group_member)"
        )
        size, roofs, ops, ros, audit, members = cur.fetchone()
    return {"size_mb": round(size / 2**20), "rooftops": roofs, "jobs": ops, "repair_orders": ros, "audit_rows": audit, "group_members": members}


def probe(base_url: str, sample: int, tag: str, label: str, pool: int = 0) -> dict:
    import httpx
    import jwt

    from pravex.config import get_settings

    cfg = get_settings()
    routes = ("/api/v1/workshop/overview", "/api/v1/repair-orders", "/api/v1/blast-radius", "/api/v1/confidence", "/api/v1/ledger", "/api/v1/network")
    lat: dict[str, list[float]] = {}
    errors = 0
    for i in random.Random(1).sample(range(pool or sample * 2), sample):
        tenant, roof = f"tenant-{tag}-{i // GROUP:03d}", f"roof-{tag}-{i:05d}"
        now = int(time.time())
        claims = {
            "sub": f"m{i}",
            "role": "service_manager",
            "tenant_id": tenant,
            "rooftop_id": roof,
            "iss": cfg.jwt_issuer,
            "aud": cfg.jwt_audience,
            "iat": now,
            "exp": now + 3600,
        }
        h = {"Authorization": f"Bearer {jwt.encode(claims, cfg.jwt_secret, algorithm='HS256')}"}
        with httpx.Client(base_url=base_url, headers=h, timeout=120) as c:
            calls = [("GET", r, None) for r in routes] + [
                ("POST", "/api/v1/network/quote", {"jobs": [{"duration_min": 60, "required_skill": "general"}]}),
                ("POST", "/api/v1/recovery/run", {}),
            ]
            for m, path, body in calls:
                t = time.perf_counter()
                resp = c.request(m, path, json=body)
                lat.setdefault(path, []).append((time.perf_counter() - t) * 1000)
                if resp.status_code >= 500:
                    errors += 1
                if path == "/api/v1/recovery/run" and resp.status_code == 200 and resp.json().get("proposal"):
                    pid = resp.json()["proposal"]["proposal_id"]
                    t = time.perf_counter()
                    a = c.post(f"/api/v1/proposals/{pid}/approve", json={"reason": "scale probe"})
                    lat.setdefault("/api/v1/proposals/{id}/approve", []).append((time.perf_counter() - t) * 1000)
                    errors += a.status_code >= 500

    def q(v: list[float], p: float) -> float:
        s = sorted(v)
        return round(s[min(len(s) - 1, int(p * len(s)))], 1)

    return {
        "label": label,
        "database": db_stats(),
        "sample_rooftops": sample,
        "errors_5xx": errors,
        "routes": {k: {"n": len(v), "p50_ms": q(v, 0.5), "p95_ms": q(v, 0.95)} for k, v in lat.items()},
    }


def _plan_one(i: int) -> dict:
    from benchmarks.scale_suite import W
    from tests.production.oracle import check_plan

    from pravex.agents.reference_agents import build_recovery_proposal
    from pravex.planning.baselines import baseline_plans
    from pravex.planning.hybrid import plan_hybrid
    from pravex.services.confidence import promise_confidence
    from pravex.verify.constraints import IndependentVerifier

    days, busy = _BUSY
    snap, d = _rooftop(i, days, busy, "fleet")
    t = time.perf_counter()
    res = plan_hybrid(snap, weights=W)
    b = baseline_plans(snap, W, include_best_rule=False, cache=res.rule_cache)
    promise_confidence(snap, res.best.ops)
    prop = build_recovery_proposal(snap, res.best.ops, res.best.sourcing, proposer_id="tk", idempotency_key=f"tk-{i}")
    ok = prop is None or IndependentVerifier().verify(prop, snap).ok
    path = time.perf_counter() - t
    ov = {p: o.eta_p90_min for p, o in res.best.sourcing.items() if o.offer_id}
    return {
        "i": i,
        "day": d.isoformat(),
        "jobs": len(snap.operations),
        "path_s": round(path, 2),
        "broken_advisor": b["B2_advisor_rule"].cost.late_ro_count,
        "broken_pravex": res.best.cost.late_ro_count,
        "verified": ok,
        "oracle_ok": check_plan(snap, res.best.ops, ov).ok,
    }


_BUSY: tuple = ()


def _init() -> None:
    global _BUSY
    _BUSY = _busy_days()


def fleet(n: int, workers: int) -> dict:
    t0 = time.perf_counter()
    rows = []
    with ProcessPoolExecutor(max_workers=workers, initializer=_init) as ex:
        for k, r in enumerate(ex.map(_plan_one, range(n), chunksize=4)):
            rows.append(r)
            if (k + 1) % 50 == 0:
                print(f"fleet {k + 1}/{n} jobs {sum(x['jobs'] for x in rows):,} ({time.perf_counter() - t0:.0f}s)", flush=True)
    wall = time.perf_counter() - t0
    cores = os.cpu_count() or 1
    per_core_hour = n / wall * 3600 / cores
    peak = 3000 * RECOVERIES_PER_ROOFTOP_DAY * PEAK_HOUR_SHARE
    adv, px = sum(r["broken_advisor"] for r in rows), sum(r["broken_pravex"] for r in rows)
    paths = sorted(r["path_s"] for r in rows)
    return {
        "rooftops": n,
        "jobs": sum(r["jobs"] for r in rows),
        "workers": workers,
        "cores": cores,
        "wall_s": round(wall),
        "recoveries_per_hour": round(n / wall * 3600),
        "recoveries_per_core_hour": round(per_core_hour),
        "path_p50_s": paths[len(paths) // 2],
        "path_p95_s": paths[int(0.95 * (len(paths) - 1))],
        "verified_pct": round(100 * sum(r["verified"] for r in rows) / n, 2),
        "oracle_ok_pct": round(100 * sum(r["oracle_ok"] for r in rows) / n, 2),
        "no_more_broken_than_advisor_pct": round(100 * sum(r["broken_pravex"] <= r["broken_advisor"] for r in rows) / n, 1),
        "breaks_prevented_pct": round(100 * (1 - px / adv), 1) if adv else None,
        "tekion_peak_hour": {
            "rooftops": 3000,
            "recoveries_per_rooftop_day": RECOVERIES_PER_ROOFTOP_DAY,
            "peak_hour_share": PEAK_HOUR_SHARE,
            "recoveries_in_peak_hour": round(peak),
            "cores_needed": round(peak / per_core_hour, 1),
        },
        "rows": rows,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", choices=["seed", "probe", "fleet", "stats"], required=True)
    ap.add_argument("--rooftops", type=int, default=3000)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--sample", type=int, default=30)
    ap.add_argument("--tag", default="tk")
    ap.add_argument("--label", default="")
    ap.add_argument("--pool", type=int, default=0, help="probe rooftops drawn from the first POOL seeded (default 2 x sample)")
    ap.add_argument("--base-url", default="http://127.0.0.1:8011")
    a = ap.parse_args()
    out = json.loads(OUT.read_text()) if OUT.exists() else {}
    if a.part == "seed":
        out["seed"] = seed(a.rooftops, a.workers, a.tag)
        print(json.dumps(out["seed"], indent=1))
    elif a.part == "probe":
        out.setdefault("probe", {})[a.label] = probe(a.base_url, a.sample, a.tag, a.label, a.pool)
        print(json.dumps(out["probe"][a.label], indent=1))
    elif a.part == "fleet":
        out["fleet"] = fleet(a.rooftops, a.workers)
        print(json.dumps({k: v for k, v in out["fleet"].items() if k != "rows"}, indent=1))
    else:
        print(json.dumps(db_stats()))
    OUT.write_text(json.dumps(out, indent=2))
