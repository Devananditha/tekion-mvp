"""Drive the golden path over HTTP against a running API and print a short transcript.

make up && make golden
"""

from __future__ import annotations

import argparse
import time

import httpx
import jwt

from pravex.config import get_settings


def token(sub: str, role: str, tenant: str, rooftop: str) -> str:
    cfg = get_settings()
    now = int(time.time())
    return jwt.encode(
        {"sub": sub, "role": role, "tenant_id": tenant, "rooftop_id": rooftop, "iss": cfg.jwt_issuer, "aud": cfg.jwt_audience, "iat": now, "exp": now + 900},
        cfg.jwt_secret,
        algorithm="HS256",
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://localhost:8000")
    ap.add_argument("--seed", type=int, default=1004)
    ap.add_argument("--archetype", default="metro")
    a = ap.parse_args()
    tenant, roof = "tenant-demo", f"roof-golden-{int(time.time())}"
    h = {"Authorization": f"Bearer {token('mgr-anita', 'service_manager', tenant, roof)}"}
    with httpx.Client(base_url=a.base_url, headers=h, timeout=60) as c:
        sc = c.post("/api/v1/demo/scenario", json={"seed": a.seed, "archetype": a.archetype}).raise_for_status().json()
        print(f"1. Loaded {a.archetype} day: {sc['counts']['repair_orders']} ROs, disruptions: {[d['kind'] for d in sc['disruptions']]}")
        br = c.get("/api/v1/blast-radius").raise_for_status().json()["summary"]
        print(f"2. Blast radius: {br['broken_jobs']} broken jobs, {br['ros_at_risk']} promises at risk")
        run = c.post("/api/v1/recovery/run").raise_for_status().json()
        ev = run["evidence"]
        print(
            f"3. Recovery ({ev['planner']}, {ev['elapsed_ms']:.0f} ms): ${ev['baseline_costs']['B2_advisor_rule']['total_usd']:.0f} -> ${ev['pravex_cost']['total_usd']:.0f} "
            f"(saves ${ev['saving_vs_advisor_usd']:.0f} vs advisor rule); verifier ok={run['verification']['ok']}"
        )
        pid = run["proposal"]["proposal_id"]
        cm = c.post(f"/api/v1/proposals/{pid}/approve", json={"reason": "Protect waiter promises"}).json()
        print(f"4. Manager approval -> {cm['status']} (state v{cm.get('new_state_version')}, {len(cm.get('outbox_ids', []))} outbox intents)")
        time.sleep(3)
        ob = c.get("/api/v1/outbox").json()["counts"]
        print(f"5. Outbox (shadow DMS sink): {ob}")
        audit = c.get("/api/v1/audit/verify").json()
        print(f"6. Audit chain ok={audit['ok']} rows={audit['row_count']}")
        val = c.get("/api/v1/value/summary").json()
        print(f"7. Value ledger: {val['committed_runs']} committed run(s), ${val['saving_vs_advisor_usd']:.0f} modelled saving vs advisor rule")


if __name__ == "__main__":
    main()
