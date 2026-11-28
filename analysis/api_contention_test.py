"""Black-box Promise Kernel contention test against a REAL uvicorn server (separate process, real sockets).
Usage: PRAVEX_DB_PATH=/tmp/c.db uvicorn app.main:app --port 8765 &  ;  python analysis/api_contention_test.py http://127.0.0.1:8765 [rounds]
Checks (per round): single winner under barrier-synchronised concurrent approvals; loser = 409 STALE_READ_SET/OCC_VERSION_MISMATCH;
exactly 3 outbox intents; state_version +1; then a deterministic phase proving the stale rejection leaves business state,
entity versions and outbox digest byte-identical and adds exactly one STALE_COMMIT_REJECTED audit row."""
import hashlib, json, sys, threading, time
import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"
ROUNDS = int(sys.argv[2]) if len(sys.argv) > 2 else 25
H = lambda o: hashlib.sha256(json.dumps(o, sort_keys=True, default=str).encode()).hexdigest()[:16]
fails, log = [], []

def snap(c):
    st = c.get("/api/v1/state").json(); rp = c.get("/api/v1/replay/S-MATH-01").json()
    state = st.get("state", st)
    volatile = {"readiness", "updated_at"}
    core = {k: v for k, v in state.items() if k not in volatile}
    return {"state_hash": H(core), "state_version": state["state_version"], "outbox_digest": H(rp["outbox"]), "outbox_n": len(rp["outbox"]),
            "audit_n": len(rp["audit"]), "audit_types": [a["event_type"] for a in rp["audit"]]}

def check(cond, msg):
    if not cond: fails.append(msg)

def mk(c):
    p = c.post("/api/v1/recovery/proposals").json(); pid = p["proposal_id"]
    v = c.post(f"/api/v1/proposals/{pid}/verify").json()
    check(v.get("verdict") == "PASS", f"verify {pid}: {v.get('verdict')}")
    return pid

body = {"decision": "APPROVE", "reason": "Black-box contention test."}
with httpx.Client(base_url=BASE, timeout=30) as c:
    check(c.get("/health").status_code == 200, "health")
    for rnd in range(1, ROUNDS + 1):
        c.post("/api/v1/demo/reset")
        s0 = snap(c); a, b = mk(c), mk(c)
        # ---- phase 1: true concurrency
        barrier = threading.Barrier(2); out = {}
        def go(pid):
            with httpx.Client(base_url=BASE, timeout=30) as cc:
                barrier.wait(); out[pid] = cc.post(f"/api/v1/proposals/{pid}/approve", json=body)
        ts = [threading.Thread(target=go, args=(p,)) for p in (a, b)]; [t.start() for t in ts]; [t.join() for t in ts]
        codes = sorted(r.status_code for r in out.values()); check(codes == [200, 409], f"round {rnd}: statuses {codes}")
        for r in out.values():
            if r.status_code == 409:
                d = r.json()["detail"]; check(d["code"] == "STALE_READ_SET" and d["occ_code"] == "OCC_VERSION_MISMATCH", f"round {rnd}: loser detail {d}")
        s1 = snap(c)
        check(s1["outbox_n"] == 3, f"round {rnd}: outbox {s1['outbox_n']}"); check(s1["state_version"] == s0["state_version"] + 1, f"round {rnd}: version {s0['state_version']}->{s1['state_version']}")
        check(s1["audit_types"].count("STALE_COMMIT_REJECTED") == 1, f"round {rnd}: stale audit rows {s1['audit_types'].count('STALE_COMMIT_REJECTED')}")
        # ---- phase 2: deterministic zero-side-effect proof (fresh round)
        c.post("/api/v1/demo/reset"); a, b = mk(c), mk(c)
        w = c.post(f"/api/v1/proposals/{a}/approve", json=body); check(w.status_code == 200, f"round {rnd}: winner {w.status_code}")
        before = snap(c)
        l = c.post(f"/api/v1/proposals/{b}/approve", json=body); check(l.status_code == 409, f"round {rnd}: loser {l.status_code}")
        after = snap(c)
        for k in ("state_hash", "state_version", "outbox_digest", "outbox_n"):
            check(before[k] == after[k], f"round {rnd}: {k} changed on stale rejection {before[k]} -> {after[k]}")
        check(after["audit_n"] == before["audit_n"] + 1 and after["audit_types"][-1] == "STALE_COMMIT_REJECTED", f"round {rnd}: audit delta {before['audit_n']}->{after['audit_n']} last={after['audit_types'][-1]}")
        # duplicate approve of the winner (same key): no second state change / outbox
        k = {"decision": "APPROVE", "reason": "dup check", "idempotency_key": f"dup-{rnd}-{time.time_ns()}"}
        c.post("/api/v1/demo/reset"); p = mk(c)
        r1 = c.post(f"/api/v1/proposals/{p}/approve", json=k); mid = snap(c); r2 = c.post(f"/api/v1/proposals/{p}/approve", json=k); end = snap(c)
        check(r1.status_code == 200 and r2.status_code == 200 and r2.json().get("duplicate") is True, f"round {rnd}: duplicate handling {r1.status_code}/{r2.status_code}")
        check(mid["state_hash"] == end["state_hash"] and mid["outbox_digest"] == end["outbox_digest"], f"round {rnd}: duplicate changed state/outbox")
        # unauthorized role: rejected server-side, nothing changes
        c.post("/api/v1/demo/reset"); p = mk(c); pre = snap(c)
        u = c.post(f"/api/v1/proposals/{p}/approve", json=body, headers={"X-Role": "service_advisor"}); post = snap(c)
        check(u.status_code == 403 and u.json()["detail"]["code"] == "AUTHORITY_DENIED", f"round {rnd}: unauthorized {u.status_code}")
        check(pre["state_hash"] == post["state_hash"] and pre["outbox_digest"] == post["outbox_digest"], f"round {rnd}: unauthorized changed state/outbox")
        log.append({"round": rnd, "concurrent_statuses": codes, "loser_before_after_state_hash": [before["state_hash"], after["state_hash"]], "outbox_digest": after["outbox_digest"]})
res = {"base": BASE, "rounds": ROUNDS, "failures": fails, "passed": not fails, "sample": log[:3]}
json.dump(res, open("data/api_contention_report.json", "w"), indent=1)
print(json.dumps({k: res[k] for k in ("rounds", "passed")}), "failures:", fails[:10])
sys.exit(0 if not fails else 1)
