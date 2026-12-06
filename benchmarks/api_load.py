"""API load test against a running PRAVEX server (use Postgres for production numbers).

Many rooftops at once, each with its own manager token. Every rooftop loads a disrupted day, then the
manager screens are polled the way a busy service lane would (workshop, repair orders, blast radius,
confidence, outbox, ledger) while recoveries are run and approved. Reported per route: p50/p95/p99 latency
and errors; overall: throughput, error rate, and the server's peak memory (RSS) if its pid is given.

  PRAVEX_ENV=dev PRAVEX_DATABASE_URL=postgresql+psycopg://... uvicorn pravex.api.app:create_app --factory --workers 2
  PYTHONPATH=backend python benchmarks/api_load.py --rooftops 40 --readers 6 --duration 60 --server-pid <pid>
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import statistics
import time
from collections import defaultdict
from pathlib import Path

import httpx
import jwt

from pravex.config import get_settings

ROOT = Path(__file__).resolve().parents[1]
READS = (
    "/api/v1/workshop/overview",
    "/api/v1/repair-orders",
    "/api/v1/blast-radius",
    "/api/v1/confidence",
    "/api/v1/outbox",
    "/api/v1/ledger",
    "/api/v1/state",
    "/api/v1/activity",
)


def token(sub: str, role: str, tenant: str, rooftop: str) -> str:
    cfg = get_settings()
    now = int(time.time())
    claims = {
        "sub": sub,
        "role": role,
        "tenant_id": tenant,
        "rooftop_id": rooftop,
        "iss": cfg.jwt_issuer,
        "aud": cfg.jwt_audience,
        "iat": now,
        "exp": now + 3600,
    }
    return jwt.encode(claims, cfg.jwt_secret, algorithm="HS256")


class Stats:
    def __init__(self) -> None:
        self.lat: dict[str, list[float]] = defaultdict(list)
        self.err: dict[str, int] = defaultdict(int)
        self.shed: dict[str, int] = defaultdict(int)  # 503 + Retry-After: planners busy, by design
        self.codes: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))

    async def call(self, c: httpx.AsyncClient, method: str, path: str, key: str | None = None, **kw) -> httpx.Response | None:
        k = key or path
        t = time.perf_counter()
        try:
            r = await c.request(method, path, **kw)
        except httpx.HTTPError:
            self.err[k] += 1
            self.lat[k].append((time.perf_counter() - t) * 1000)
            return None
        self.lat[k].append((time.perf_counter() - t) * 1000)
        self.codes[k][r.status_code] += 1
        if r.status_code == 503:
            self.shed[k] += 1
        elif r.status_code >= 500:
            self.err[k] += 1
        return r


def pct(v: list[float], q: float) -> float:
    s = sorted(v)
    return round(s[min(len(s) - 1, int(q * len(s)))], 1) if s else 0.0


async def rooftop(i: int, a: argparse.Namespace, st: Stats, stop: float) -> dict:
    tenant, roof = f"tenant-load-{i % 8}", f"roof-load-{a.tag}-{i:03d}"
    h = {"Authorization": f"Bearer {token(f'mgr-{i}', 'service_manager', tenant, roof)}"}
    rng = random.Random(i)
    out = {"recoveries": 0, "commits": 0, "conflicts": 0}
    async with httpx.AsyncClient(base_url=a.base_url, headers=h, timeout=120) as c:
        r = await st.call(c, "POST", "/api/v1/demo/scenario", json={"seed": 2000 + i, "archetype": a.archetype})
        if r is None or r.status_code != 200:
            return out

        async def reader() -> None:
            while time.perf_counter() < stop:
                await st.call(c, "GET", rng.choice(READS))
                await asyncio.sleep(rng.uniform(*a.read_interval))

        async def manager() -> None:
            await asyncio.sleep(rng.uniform(0, a.recovery_interval[1]))  # rooftops do not all break at the same second
            while time.perf_counter() < stop:
                if a.async_jobs:  # queue the job, then poll; the end-to-end wait is recorded as one sample
                    t_q = time.perf_counter()
                    q = await st.call(c, "POST", "/api/v1/recovery/jobs")
                    run = None
                    if q is not None and q.status_code == 202:
                        jid = q.json()["job_id"]
                        while time.perf_counter() - t_q < 180:
                            await asyncio.sleep(0.5)
                            g = await st.call(c, "GET", f"/api/v1/recovery/jobs/{jid}", key="/api/v1/recovery/jobs/{id}")
                            if g is not None and g.status_code == 200 and g.json()["status"] in ("DONE", "FAILED"):
                                run = g
                                break
                    st.lat["recovery (queued, end to end)"].append((time.perf_counter() - t_q) * 1000)
                    if run is not None and run.json()["status"] == "DONE":
                        out["recoveries"] += 1
                        prop = (run.json()["result"] or {}).get("proposal")
                        if prop:
                            ap = await st.call(
                                c,
                                "POST",
                                f"/api/v1/proposals/{prop['proposal_id']}/approve",
                                key="/api/v1/proposals/{id}/approve",
                                json={"reason": "load test"},
                            )
                            if ap is not None and ap.status_code == 200 and ap.json().get("status") == "COMMITTED":
                                out["commits"] += 1
                            elif ap is not None and ap.status_code == 409:
                                out["conflicts"] += 1
                    await asyncio.sleep(rng.uniform(*a.recovery_interval))
                    continue
                run = await st.call(c, "POST", "/api/v1/recovery/run")
                if run is not None and run.status_code == 200:
                    out["recoveries"] += 1
                    prop = run.json().get("proposal")
                    if not prop:  # nothing to change: the committed plan is already the best one
                        await asyncio.sleep(rng.uniform(*a.recovery_interval))
                        continue
                    pid = prop["proposal_id"]
                    ap = await st.call(c, "POST", f"/api/v1/proposals/{pid}/approve", key="/api/v1/proposals/{id}/approve", json={"reason": "load test"})
                    if ap is not None and ap.status_code == 200 and ap.json().get("status") == "COMMITTED":
                        out["commits"] += 1
                    elif ap is not None and ap.status_code == 409:
                        out["conflicts"] += 1
                await asyncio.sleep(rng.uniform(*a.recovery_interval))

        await asyncio.gather(manager(), *[reader() for _ in range(a.readers)])
    return out


def rss_mb(pid: int) -> float:
    total = 0
    pids = [pid]
    try:
        kids = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
        pids += [int(k) for k in kids]
    except OSError:
        pass
    for p in pids:
        try:
            for line in Path(f"/proc/{p}/status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    total += int(line.split()[1])
        except OSError:
            pass
    return round(total / 1024, 1)


async def main_async(a: argparse.Namespace) -> dict:
    st = Stats()
    peak = {"rss": 0.0}

    async def sampler() -> None:
        while not done.is_set():
            if a.server_pid:
                peak["rss"] = max(peak["rss"], rss_mb(a.server_pid))
            await asyncio.sleep(0.5)

    done = asyncio.Event()
    smp = asyncio.create_task(sampler())
    t0 = time.perf_counter()
    stop = t0 + a.duration
    res = await asyncio.gather(*[rooftop(i, a, st, stop) for i in range(a.rooftops)])
    wall = time.perf_counter() - t0
    done.set()
    await smp
    n = sum(len(v) for v in st.lat.values())
    errs = sum(st.err.values())
    routes = {
        k: {"n": len(v), "p50_ms": pct(v, 0.5), "p95_ms": pct(v, 0.95), "p99_ms": pct(v, 0.99), "errors": st.err[k], "codes": dict(st.codes[k])}
        for k, v in sorted(st.lat.items())
    }
    read_lat = [x for k, v in st.lat.items() if k in READS for x in v]
    return {
        "rooftops": a.rooftops,
        "readers_per_rooftop": a.readers,
        "duration_s": round(wall, 1),
        "requests": n,
        "throughput_rps": round(n / wall, 1),
        "error_rate_pct": round(100 * errs / max(1, n), 3),
        "recoveries_shed_503": sum(st.shed.values()),
        "read_p95_ms": pct(read_lat, 0.95),
        "read_p99_ms": pct(read_lat, 0.99),
        "recoveries": sum(r["recoveries"] for r in res),
        "commits": sum(r["commits"] for r in res),
        "stale_conflicts": sum(r["conflicts"] for r in res),
        "server_peak_rss_mb": peak["rss"] or None,
        "routes": routes,
        "cpus": os.cpu_count(),
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:8000")
    ap.add_argument("--rooftops", type=int, default=40)
    ap.add_argument("--readers", type=int, default=6)
    ap.add_argument("--duration", type=float, default=60)
    ap.add_argument("--archetype", default="metro")
    ap.add_argument("--server-pid", type=int, default=0)
    ap.add_argument(
        "--profile",
        choices=["busy", "stress"],
        default="busy",
        help="busy: screens refresh every 2-5 s, a recovery per rooftop every 1-3 min; stress: 0.05-0.4 s and 5-12 s",
    )
    ap.add_argument("--async-jobs", action="store_true", help="recover through the planner job queue (needs planner workers)")
    ap.add_argument("--tag", default=str(int(time.time())))
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "load_results.json")
    a = ap.parse_args()
    a.read_interval, a.recovery_interval = ((2.0, 5.0), (60.0, 180.0)) if a.profile == "busy" else ((0.05, 0.4), (5.0, 12.0))
    r = asyncio.run(main_async(a))
    r["profile"] = a.profile
    print(json.dumps({k: v for k, v in r.items() if k != "routes"}, indent=1))
    for k, v in r["routes"].items():
        print(f"{k:45s} n={v['n']:6d} p50={v['p50_ms']:7.1f} p95={v['p95_ms']:7.1f} p99={v['p99_ms']:7.1f} err={v['errors']}")
    prev = json.loads(a.out.read_text()) if a.out.exists() else {}
    r["async_jobs"] = a.async_jobs
    prev[f"{a.profile}{' (planner workers)' if a.async_jobs else ''}: {a.rooftops} rooftops x {a.readers} screens"] = r
    a.out.write_text(json.dumps(prev, indent=2))
    print("mean read latency", statistics.fmean([v["p50_ms"] for k, v in r["routes"].items() if k in READS]))
