"""Security and robustness over HTTP: every route, every role, forged tokens, fuzzed bodies, hostile strings.

Rules checked on *every* registered route, not a hand-picked list:
  S1  no route answers 5xx, whoever calls it and whatever the body
  S2  without a token, every /api/v1 route except the dev-session bootstrap is refused (401)
  S3  a customer (Cabin) token works only on /api/v1/cabin/*
  S4  a viewer or an agent can never reach a manager-only action
  S5  forged, expired, wrong-audience, wrong-issuer, unsigned and role-tampered JWTs are all refused
  S6  hostile strings in paths and bodies (SQL, traversal, script, huge input) never reach a 5xx
"""

from __future__ import annotations

import base64
import json
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

import jwt
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from pravex.api.app import create_app
from pravex.config import Settings

SECRET = "security-matrix-secret-0123456789abcdef0123"
ROOF = f"roof-sec-{uuid.uuid4().hex[:6]}"
OPEN_ROUTES = {"/api/v1/demo/session", "/api/v1/demo/cabin-session"}  # dev-only bootstrap, refused outside PRAVEX_ENV=dev
MANAGER_ONLY = {
    ("POST", "/api/v1/recovery/run"),
    ("POST", "/api/v1/proposals/{proposal_id}/approve"),
    ("POST", "/api/v1/confidence/protect"),
    ("POST", "/api/v1/arena/run"),
    ("POST", "/api/v1/intake/confirm"),
    ("POST", "/api/v1/import/repair-orders"),
    ("POST", "/api/v1/demo/hub-fixture"),
    ("POST", "/api/v1/promise/quote"),
    ("GET", "/api/v1/network"),
    ("POST", "/api/v1/network/quote"),
    ("PUT", "/api/v1/network/membership"),
    ("POST", "/api/v1/demo/network"),
    ("POST", "/api/v1/recovery/jobs"),
    ("GET", "/api/v1/recovery/jobs/{job_id}"),
    ("GET", "/api/v1/promise/calibration"),
    ("PUT", "/api/v1/promise/calibration"),
    ("POST", "/api/v1/demo/engine-finding"),
}


def _tok(
    role: str, *, sub: str | None = None, secret: str = SECRET, exp: int = 600, aud: str = "pravex-api", iss: str = "https://auth.pravex.local", **extra: Any
) -> str:
    now = int(time.time())
    claims = {
        "sub": sub or f"{role}-sec",
        "role": role,
        "tenant_id": "tenant-sec",
        "rooftop_id": ROOF,
        "iss": iss,
        "aud": aud,
        "iat": now,
        "exp": now + exp,
        **extra,
    }
    return jwt.encode(claims, secret, algorithm="HS256")


def _h(t: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(scope="module")
def client() -> TestClient:
    url = f"sqlite:///{Path(tempfile.mkdtemp()) / 'sec.db'}"
    c = TestClient(
        create_app(Settings(env="test", database_url=url, jwt_secret=SECRET, enable_demo_routes=True, enable_ai_intake=True)), raise_server_exceptions=False
    )
    assert c.post("/api/v1/demo/hub-fixture", json={}, headers=_h(_tok("service_manager"))).status_code == 200
    return c


def _routes(client: TestClient) -> list[tuple[str, str]]:
    out = []
    for r in client.app.routes:  # type: ignore[attr-defined]
        if isinstance(r, APIRoute) and r.path.startswith("/api/v1"):
            for m in sorted(r.methods - {"HEAD", "OPTIONS"}):
                out.append((m, r.path))
    return out


def _fill(path: str) -> str:
    return (
        path.replace("{proposal_id}", str(uuid.uuid4()))
        .replace("{ro_id}", "RO-207")
        .replace("{asset_id}", "supra_a80")
        .replace("{job_id}", "PJ-0123456789abcdef")
    )


def _call(c: TestClient, method: str, path: str, headers: dict[str, str] | None = None, body: Any = None):  # type: ignore[no-untyped-def]
    return c.request(method, _fill(path), headers=headers or {}, json=({} if body is None else body) if method == "POST" else None)


def test_route_inventory_is_large(client: TestClient) -> None:
    assert len(_routes(client)) >= 45


def test_s1_s2_s3_s4_every_route_every_role(client: TestClient) -> None:
    roles = {
        "anonymous": None,
        "viewer": _tok("viewer"),
        "agent": _tok("agent", sub="agent-sec"),
        "customer": _tok("customer", vehicle_token="tok-none"),
        "manager": _tok("service_manager"),
    }
    failures: list[str] = []
    checked = 0
    for method, path in _routes(client):
        if path.startswith("/api/v1/demo/") and method == "POST" and path not in OPEN_ROUTES and "hub-fixture" in path:
            continue  # reloading the demo day mid-test would change the state under the other checks
        for role, tok in roles.items():
            r = _call(client, method, path, _h(tok) if tok else None)
            checked += 1
            if r.status_code >= 500:
                failures.append(f"S1 {role} {method} {path} -> {r.status_code}")
            if role == "anonymous" and path not in OPEN_ROUTES and r.status_code not in (401, 403):
                failures.append(f"S2 anonymous {method} {path} -> {r.status_code}")
            if role == "customer" and not path.startswith("/api/v1/cabin/") and path not in OPEN_ROUTES and r.status_code not in (401, 403):
                failures.append(f"S3 customer {method} {path} -> {r.status_code}")
            if role in ("viewer", "agent", "customer") and (method, path) in MANAGER_ONLY and r.status_code not in (401, 403):
                failures.append(f"S4 {role} {method} {path} -> {r.status_code}")
    assert checked >= 200
    assert not failures, failures[:15]


@pytest.mark.parametrize(
    "label,token",
    [
        ("wrong secret", _tok("service_manager", secret="not-the-secret-0123456789abcdef0123")),
        ("expired", _tok("service_manager", exp=-10)),
        ("wrong audience", _tok("service_manager", aud="someone-else")),
        ("wrong issuer", _tok("service_manager", iss="https://evil.example")),
        ("garbage", "not.a.jwt"),
        ("empty", ""),
    ],
)
def test_s5_forged_tokens_are_refused(client: TestClient, label: str, token: str) -> None:
    for path in ("/api/v1/state", "/api/v1/ledger"):
        assert client.get(path, headers=_h(token)).status_code == 401, label
    assert client.post("/api/v1/recovery/run", json={}, headers=_h(token)).status_code == 401, label


def test_s5_unsigned_and_role_tampered_tokens(client: TestClient) -> None:
    good = _tok("viewer")
    head, payload, sig = good.split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=="))
    claims["role"] = "service_manager"
    forged = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    assert client.post("/api/v1/recovery/run", json={}, headers=_h(f"{head}.{forged}.{sig}")).status_code == 401
    none_head = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').rstrip(b"=").decode()
    assert client.get("/api/v1/state", headers=_h(f"{none_head}.{forged}.")).status_code == 401
    assert client.get("/api/v1/state", headers={**_h(_tok("viewer")), "X-Tenant-ID": "another-tenant"}).status_code in (401, 403)
    assert client.get("/api/v1/state", headers=_h(_tok("superadmin"))).status_code == 403, (
        "a signed token with an unknown role is authenticated but not authorised"
    )


HOSTILE = ["' OR 1=1 --", "../../etc/passwd", "<script>alert(1)</script>", "RO-207; DROP TABLE audit_log;", "\u0000", "%00", "${jndi:ldap://x}", "A" * 5000]


@pytest.mark.parametrize("s", HOSTILE)
def test_s6_hostile_strings(client: TestClient, s: str) -> None:
    m = _h(_tok("service_manager"))
    from urllib.parse import quote

    s_path = quote(s, safe="")  # a client cannot put a raw NUL in a URL; the encoded form still reaches the API
    for path in (f"/api/v1/repair-orders/{s_path}", f"/api/v1/repair-orders/{s_path}/component-bindings", f"/api/v1/vehicle-models/{s_path}/asset-manifest"):
        assert client.get(path, headers=m).status_code < 500
    assert client.post("/api/v1/intake/extract", json={"text": s}, headers=m).status_code in (200, 422)
    assert client.post("/api/v1/intake/confirm", json={"text": s, "part_id": s[:64] or "x", "revised_eta_min": 600}, headers=m).status_code in (409, 422)
    assert client.post("/api/v1/ai/explain", json={"ro_id": s[:64]}, headers=m).status_code < 500
    assert client.post("/api/v1/whatif", json={"kind": s[:32], "target_id": s[:64] or "x", "delay_min": 30}, headers=m).status_code < 500


JSON = st.recursive(
    st.none() | st.booleans() | st.integers(-(10**9), 10**9) | st.floats(allow_nan=False, allow_infinity=False) | st.text(max_size=40),
    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(st.text(max_size=12), inner, max_size=4),
    max_leaves=12,
)
FUZZ_ROUTES = [
    "/api/v1/recovery/run",
    "/api/v1/intake/extract",
    "/api/v1/intake/confirm",
    "/api/v1/whatif",
    "/api/v1/ai/explain",
    "/api/v1/cabin/report/analyse",
    "/api/v1/cabin/appointments",
    "/api/v1/proposals",
    "/api/v1/events",
    "/api/v1/readiness/evaluate",
]


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(route=st.sampled_from(FUZZ_ROUTES), body=JSON)
def test_s1_fuzzed_bodies_never_crash_the_api(client: TestClient, route: str, body: Any) -> None:
    for role in ("service_manager", "customer"):
        extra = {"vehicle_token": "tok-none"} if role == "customer" else {}
        r = client.post(route, json=body, headers=_h(_tok(role, **extra)))
        assert r.status_code < 500, (route, body, r.status_code, r.text[:200])
