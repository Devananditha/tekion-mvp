"""Manager Operations Hub over HTTP: every endpoint the dashboard calls, against the real app.

Flow (blueprint s16): session -> hub fixture -> overview -> hotspots -> RO-207 detail/bindings ->
disruptions -> recovery -> assurance -> approve -> replay -> engine finding re-maps RO-318.
Runs on SQLite by default and on PostgreSQL when PRAVEX_DATABASE_URL points at one.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import uuid
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient

from pravex.api.app import create_app
from pravex.config import Settings
from pravex.services.dashboard import load_manifest
from pravex.sim.repair_semantics import for_job

SECRET = "test-secret-for-hub-api-0123456789abcdef"
ROOF = f"roof-hub-{uuid.uuid4().hex[:8]}"


def _token(sub: str, role: str, rooftop: str = ROOF) -> str:
    now = int(time.time())
    claims = {
        "sub": sub,
        "role": role,
        "tenant_id": "tenant-hub",
        "rooftop_id": rooftop,
        "iss": "https://auth.pravex.local",
        "aud": "pravex-api",
        "iat": now,
        "exp": now + 600,
    }
    return jwt.encode(claims, SECRET, algorithm="HS256")


def _h(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture(scope="module")
def client() -> TestClient:
    url = os.getenv("PRAVEX_DATABASE_URL", "")
    if not url.startswith("postgres"):
        url = f"sqlite:///{Path(tempfile.mkdtemp()) / 'hub.db'}"
    cfg = Settings(env="test", database_url=url, jwt_secret=SECRET, enable_demo_routes=True)
    return TestClient(create_app(cfg))


@pytest.fixture(scope="module")
def mgr(client: TestClient) -> str:
    tok = _token("mgr-hub", "service_manager")
    r = client.post("/api/v1/demo/hub-fixture", json={}, headers=_h(tok))
    assert r.status_code == 200, r.text
    assert {d["kind"] for d in r.json()["disruptions"]} >= {"PARTS_DELAY"}
    return tok


def test_manifest_matches_glb_and_semantics() -> None:
    m = load_manifest()
    ids = [c["component_id"] for c in m["components"]]
    assert len(ids) == len(set(ids)), "component ids must be unique"
    nodes = [c["gltf_node_name"] for c in m["components"]]
    assert len(nodes) == len(set(nodes))
    glb = Path(__file__).resolve().parents[2] / "frontend" / "public" / "models" / "supra_a80_v1.glb"
    if glb.exists():
        raw = glb.read_bytes()
        n = int.from_bytes(raw[12:16], "little")
        names = {x.get("name") for x in json.loads(raw[20 : 20 + n])["nodes"]}
        missing = [x for x in nodes if x not in names]
        assert not missing, f"manifest nodes missing from GLB: {missing[:5]}"
    import random

    rng = random.Random(0)
    for job in ("brakes", "maintenance", "electrical", "diagnosis", "alignment", "transmission", "ev_service"):
        for _ in range(60):
            s = for_job(job, rng, has_part=True)
            assert all(c in ids for c in s.components), (job, s.components)
            assert (s.mapping_state == "EXACT_PART") == bool(s.components)


def test_demo_session_issues_scoped_token(client: TestClient) -> None:
    r = client.post("/api/v1/demo/session")
    assert r.status_code == 200
    body = r.json()
    claims = jwt.decode(body["token"], SECRET, algorithms=["HS256"], audience="pravex-api")
    assert claims["role"] == "service_manager" and claims["rooftop_id"] == "roof-hub"


def test_overview_and_lists(client: TestClient, mgr: str) -> None:
    o = client.get("/api/v1/workshop/overview", headers=_h(mgr)).json()
    assert o["open_ros"] > 0 and o["data_provenance"] == "SYNTHETIC_DEMO_DATA" and o["tools"] is None
    assert 0 <= o["bay_utilization_pct"] <= 100 and o["bays"]["total"] >= o["bays"]["online"]
    ros = client.get("/api/v1/repair-orders", headers=_h(mgr)).json()["repair_orders"]
    ids = [r["ro_id"] for r in ros]
    assert "RO-207" in ids and "RO-318" in ids and not any(i < "RO-200" for i in ids)
    assert sum(1 for r in ros if r["status"] != "ON_TRACK") == o["open_ros"] - o["status_counts"].get("ON_TRACK", 0)


def test_hotspots_and_bindings(client: TestClient, mgr: str) -> None:
    hs = client.get("/api/v1/vehicle/hotspots", headers=_h(mgr)).json()
    fr = [h for h in hs["hotspots"] if any(i["ro_id"] == "RO-207" for i in h["items"])]
    assert fr and fr[0]["assembly_id"] == "corner_FR" and fr[0]["explodable"] and fr[0]["critical"]
    assert not any(i["mapping_state"] == "UNRESOLVED" for h in hs["hotspots"] for i in h["items"]), "unresolved work never gets a dot"
    b = client.get("/api/v1/repair-orders/RO-207/component-bindings", headers=_h(mgr)).json()["bindings"]
    assert b[-1]["component_ids"] == ["brake_pad_inner_FR", "brake_pad_outer_FR"] and b[-1]["explodable"]
    e = client.get("/api/v1/repair-orders/RO-318/component-bindings", headers=_h(mgr)).json()["bindings"]
    assert e[0]["mapping_state"] == "SUBSYSTEM_ONLY" and not e[0]["explodable"] and e[0]["component_ids"] == []
    d = client.get("/api/v1/repair-orders/RO-207", headers=_h(mgr)).json()
    assert d["operations"][-1]["parts"][0]["part_id"] == "SYN-PAD-FR-0001" and d["procedure"] is None
    assert client.get("/api/v1/repair-orders/RO-999", headers=_h(mgr)).status_code == 404


def test_disruption_recovery_assurance_commit(client: TestClient, mgr: str) -> None:
    d = client.get("/api/v1/disruptions", headers=_h(mgr)).json()
    assert d["cards"] and d["impact_series"]["recovered"] is None and len(d["impact_series"]["planned"]) == 11
    r = client.post("/api/v1/recovery/run", json={}, headers=_h(mgr))
    assert r.status_code == 200, r.text
    run = r.json()
    ev = run["evidence"]
    assert {v["variant_id"] for v in ev["variants"]} >= {"B0_wait", "B2_advisor_rule", "PRAVEX"}
    assert ev["impact"]["label"].startswith("modelled")
    assert run["verification"]["ok"]
    pid = run["proposal"]["proposal_id"]
    latest = client.get("/api/v1/recovery/runs/latest", headers=_h(mgr)).json()
    assert latest["is_current"] and latest["proposal"]["proposal_id"] == pid
    d2 = client.get("/api/v1/disruptions", headers=_h(mgr)).json()
    assert d2["impact_series"]["recovered"] is not None
    a = client.get(f"/api/v1/proposals/{pid}/assurance", headers=_h(mgr)).json()
    assert [c["constraint_id"] for c in a["checks"]] == [f"C{i}" for i in range(1, 8)]
    assert all(c["result"] == "PASS" for c in a["checks"]) and a["freshness"]["fresh"]
    x = client.post("/api/v1/ai/explain", json={"ro_id": "RO-207"}, headers=_h(mgr)).json()
    assert x["source"] == "deterministic" and any("RO-207" in line for line in x["lines"])
    c = client.post(f"/api/v1/proposals/{pid}/approve", json={"reason": "hub e2e approval"}, headers=_h(mgr))
    assert c.status_code == 200, c.text
    rp = client.get(f"/api/v1/replay/{pid}", headers=_h(mgr)).json()
    assert rp["proposal"]["status"] == "COMMITTED" and rp["approvals"][0]["actor_id"] == "mgr-hub"
    after = client.get("/api/v1/recovery/runs/latest", headers=_h(mgr)).json()
    assert after["is_current"] and after["proposal"]["status"] == "COMMITTED", "a run stays current after its own commit"
    acts = client.get("/api/v1/activity", headers=_h(mgr)).json()["items"]
    assert acts[0]["kind"] in ("COMMITTED", "PROPOSAL_COMMITTED", "OUTBOX_ENQUEUED") or any(i["kind"].startswith("COMMIT") for i in acts[:5])


def test_whatif_is_sandboxed(client: TestClient, mgr: str) -> None:
    before = client.get("/api/v1/state", headers=_h(mgr)).json()["snapshot"]["state_version"]
    r = client.post("/api/v1/whatif", json={"kind": "PARTS_DELAY", "target_id": "SYN-PAD-FR-0001", "delay_min": 120, "budget_s": 0.6}, headers=_h(mgr))
    assert r.status_code == 200, r.text
    w = r.json()
    assert w["sandbox"] and w["accepted"] and w["scenario_pravex"]["cost_usd"] <= w["scenario_no_action"]["cost_usd"] + 1e-6
    after = client.get("/api/v1/state", headers=_h(mgr)).json()["snapshot"]["state_version"]
    assert before == after
    assert client.post("/api/v1/whatif", json={"kind": "BAY_OUTAGE", "target_id": "B-99"}, headers=_h(mgr)).status_code == 404


def test_engine_finding_remaps_and_is_audited(client: TestClient, mgr: str) -> None:
    r = client.post("/api/v1/demo/engine-finding", headers=_h(mgr))
    assert r.status_code == 200, r.text
    b = client.get("/api/v1/repair-orders/RO-318/component-bindings", headers=_h(mgr)).json()["bindings"][0]
    assert b["mapping_state"] == "EXACT_PART" and b["component_ids"] == ["alternator", "accessory_drive_belt"] and b["assembly_id"] == "engine_bay"
    kinds = [i["kind"] for i in client.get("/api/v1/activity", headers=_h(mgr)).json()["items"]]
    assert "SOURCE_SYNC" in kinds
    assert client.get("/api/v1/audit/verify", headers=_h(mgr)).json()["ok"]


def test_viewer_cannot_mutate_and_scope_is_enforced(client: TestClient, mgr: str) -> None:
    viewer = _token("viewer-1", "viewer")
    assert client.post("/api/v1/recovery/run", json={}, headers=_h(viewer)).status_code == 403
    other = _token("mgr-other", "service_manager", rooftop=f"roof-other-{uuid.uuid4().hex[:6]}")
    assert client.get("/api/v1/repair-orders/RO-207", headers=_h(other)).status_code in (404, 409)
    assert client.get("/api/v1/workshop/overview").status_code == 401


def test_one_marker_per_assembly_with_exact_parts_first(client: TestClient, mgr: str) -> None:
    hs = client.get("/api/v1/vehicle/hotspots", headers=_h(mgr)).json()["hotspots"]
    ids = [h["assembly_id"] for h in hs]
    assert len(ids) == len(set(ids)), "markers never stack on one assembly"
    for h in hs:
        assert h["count"] == len({i["ro_id"] for i in h["items"]})
        kinds = [i["kind"] for i in h["items"]]
        rank = {"part": 2, "assembly": 1, "subsystem": 0}
        assert [rank[k] for k in kinds] == sorted((rank[k] for k in kinds), reverse=True), "exact-part work opens first"
        assert h["explodable"] == (h["items"][0]["kind"] == "part")
