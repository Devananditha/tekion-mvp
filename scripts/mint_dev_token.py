"""Mint a development JWT (HS256) for local demos. Refuses to run outside PRAVEX_ENV=dev/test."""

from __future__ import annotations

import argparse
import time

import jwt

from pravex.config import get_settings

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sub", default="mgr-demo")
    ap.add_argument("--role", default="service_manager", choices=["viewer", "agent", "service_manager", "group_ops", "admin"])
    ap.add_argument("--tenant", default="tenant-demo")
    ap.add_argument("--rooftop", default="roof-demo")
    ap.add_argument("--ttl", type=int, default=3600)
    a = ap.parse_args()
    cfg = get_settings()
    if cfg.env not in ("dev", "test"):
        raise SystemExit("mint_dev_token is for PRAVEX_ENV=dev/test only")
    now = int(time.time())
    claims = {
        "sub": a.sub,
        "role": a.role,
        "tenant_id": a.tenant,
        "rooftop_id": a.rooftop,
        "iss": cfg.jwt_issuer,
        "aud": cfg.jwt_audience,
        "iat": now,
        "exp": now + a.ttl,
    }
    print(jwt.encode(claims, cfg.jwt_secret, algorithm="HS256"))
