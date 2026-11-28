# PRAVEX — 4-Minute Live Demo Script & 3 Video Runbooks (W8)

> **Primary Scenario:** `BLR-HERO-01` (`Metro Auto Group — Rooftop #01, Whitefield, Bengaluru · INR`)  
> **Golden Baseline Reference:** `S-MATH-01` (`Stage 2 Golden Replay · USD`, never mixed with INR)  
> **Pre-Flight Command:** Run `.\start.ps1` (Windows) or `./start.sh` (macOS/Linux), open `http://localhost:5173/`, and select `BLR-HERO-01` from the sidebar switcher (`Demo rooftop · v42`, `INR ₹`).

---

## Part A — The 4-Minute Live Judge Walkthrough (7 Beats)

| Beat | Time | Screen | Exact Action / Click | Expected Visible Result | The 1 Sentence to Say |
|---|---|---|---|---|---|
| **① Morning Shop** | `0:00–0:30` | **Overview** (`BLR-HERO-01`) | Inspect KPI tiles and 10-bay `workshop-gantt` at `4H`/`8H` zoom; click `OP-BLR-014-2` bar | `31` multi-op ROs across `10` bays (`67` ops), `INR ₹` chip, `SYNTHETIC DATA` banner, drawer shows `C3` operation chain (`OP-BLR-014-1 → 2 → 3`) | *"On Wednesday morning in our Whitefield 10-bay Bengaluru twin, 31 multi-operation repair orders are running cleanly until a heavy-bay solenoid slips +3 hours and a second technician calls out at 11:15."* |
| **② Disruption & Blast Radius** | `0:30–1:05` | **Disruptions** | Click **Disruptions** in sidebar; view blast-radius graph & **AI Intake Assistant**; extract `SYN-DEV-09` (poisoned) then `SYN-DEV-01` | Cascade graph lights up `EVT-BLR-PART-SLIP → RO-BLR-014 → B-08 → 4:00 PM promise`; poisoned input returns `ABSTAINED · PROMPT_INJECTION_DETECTED` (confirm disabled); toggling `AI Intake: OFF` keeps recovery live | *"Instead of guessing what broke, the cascade graph traces every blocked bay and promise, while optional rules-based AI intake highlights exact source spans and abstains cleanly on poisoned directives."* |
| **③ Whole-Shop Options & Explainer** | `1:05–1:45` | **Recovery** | Click **Run recovery plan** | `RO-BLR-014 can complete at 3:15 PM` (`45 min` early), `CP_SAT · OPTIMAL (PROVEN_OPTIMAL)`, `Whitefield Rush Courier` (`₹1,850` freight), `4` rejected quotes with typed reasons, 4-planner table, and `Explain this decision` (`llm_used: false`) | *"OR-Tools CP-SAT re-optimizes the whole 10-bay shop in under a second, picks an eligible hotshot quote, logs why four cheaper or stale quotes failed, and traces every explanation sentence to a ledger field."* |
| **④ Independent Verifier & Guarded Commit** | `1:45–2:25` | **Verification** | Click **Verification**; inspect C1–C7 table & read-set versions (`v42`); click **Approve & commit**, fill reason, confirm | All `C1–C7` gates `PASS`; `Service Manager` spend limit verified; state advances atomically `v42 → v43` with `3` `SIMULATED_PENDING` outbox intents | *"Before a single byte commits, an independent sweep-line verifier checks C1 through C7, verifies human spend authority, and commits state version 43 with only local simulated outbox intents."* |
| **⑤ Agent Arena (The Signature Moment)** | `2:25–3:05` | **Agent Arena** | Click **Agent Arena** → **Run live conflict race** | Two contenders read `v42` on `CONTENTION: B-08`; Winner A commits (`v43`, `3` outbox); Loser B hits **`409 / OCC_VERSION_MISMATCH (STALE_READ_SET)`** with **`0 created`**, identical `after == expected` state hash, and `never_silently_amended: true` | *"Now watch two agents race on Heavy Bay B-08 from version 42: Winner A commits version 43, while Loser B is blocked at commit time with zero business-state mutation and zero outbox side effects."* |
| **⑥ Read-Only Customer Tracker** | `3:05–3:30` | **Customer View** (`/?persona=customer`) | Click **Customer View** in Topbar; toggle tabs `My vehicle status` → `Promise card` → `Handover` | Tokenised `veh-blr-014` (`CrossTour AWD`), `READ-ONLY LEDGER PROJECTION`, immutable `4:00 PM` original promise vs `3:15 PM` (`Approved (simulated — no live message sent)`), and `3:15 PM – 3:35 PM` handover (`jdp_india_csi_2023` design target) | *"The customer sees a thin, read-only mobile projection of the exact same ledger—never an independent database, zero real PII, and zero mutation authority."* |
| **⑦ History, Hash Chain & 90-Seed Benchmark** | `3:30–4:00` | **History & audit** → **Analytics** | Click **Verify hash chain**; switch to **Analytics** (`Benchmark`, `Impact`, `Distributions`) | Hash chain shows `VALID (local_demo_sqlite)`; Analytics shows `90` paired benchmark scenarios (`30/family`), operational promises protected/day first, and `backfill = 0%` → `₹0` capacity value | *"Every decision is linked in a verifiable SHA-256 audit chain, backed by a 90-seed benchmark across all three disruption families and an impact calculator that refuses to count unbacked bay hours as cash."* |

---

## Part B — Three `< 3`-Minute Companion Video Shot-Lists

### Video 1: Service Manager Walkthrough (< 3 min)
1. Start clean on `BLR-HERO-01` (`?scenario_id=BLR-HERO-01` / Sidebar switcher), show `SYNTHETIC DATA` banner & `Claim boundary & provenance` modal (`0:00–0:25`).
2. Overview 10-bay Gantt zoom (`4H` / `8H`) & `RO-BLR-014` operation drawer (`0:25–0:55`).
3. Disruptions Blast-Radius graph + AI Intake extract (`SYN-DEV-09` abstain + `AI Intake: OFF` proof) (`0:55–1:30`).
4. Recovery (`CP_SAT · OPTIMAL`, `Explain this decision`, `Approve & commit` → `v43`) (`1:30–2:15`).
5. Agent Arena (`OCC_VERSION_MISMATCH` zero side effects) + Audit hash-chain verify + Analytics 90-seed benchmark (`2:15–2:55`).

### Video 2: Customer Promise Tracker Walkthrough (< 3 min)
1. Open `http://localhost:5173/?persona=customer` in responsive phone viewport (`390×844`) (`0:00–0:25`).
2. Screen 1 (`My vehicle status`): highlight tokenised selector `veh-blr-014`, 6-stage timeline (`Parts awaited` active), zero real PII (`0:25–0:55`).
3. Side-by-side Manager Console draft: run recovery (`3:15 PM` forecast) without committing → refresh Customer Screen 2 (`Promise card`) showing `Original promise 4:00 PM` + `Pending advisor approval` (`0:55–1:40`).
4. Manager commits → Customer Screen 2 updates to `Approved (simulated — no live message sent)` (`v43`) (`1:40–2:15`).
5. Screen 3 (`Handover`): show `3:15 PM – 3:35 PM` pickup window and `jdp_india_csi_2023` design-target disclosure (`2:15–2:45`).

### Video 3: API / Swagger Promise Kernel Walkthrough (< 3 min)
Run directly against local Uvicorn (`http://127.0.0.1:8000`) to show live HTTP `409 STALE_READ_SET` with unchanged business-state hash & outbox digest:

**PowerShell (`Invoke-RestMethod`):**
```powershell
$h = @{"X-Tenant-ID"="tenant-demo";"X-Rooftop-ID"="roof-demo";"X-Actor-ID"="demo-mgr";"X-Role"="service_manager"}
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/v1/demo/reset?scenario_id=S-MATH-01" -Headers $h | Out-Null

# Two proposals read the exact same v42 state
$pA = Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/v1/recovery/proposals" -Headers $h
$pB = Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/v1/recovery/proposals" -Headers $h
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/v1/proposals/$($pA.proposal_id)/verify" -Headers $h | Out-Null
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/v1/proposals/$($pB.proposal_id)/verify" -Headers $h | Out-Null

# Commit A -> v43
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/v1/proposals/$($pA.proposal_id)/approve" -Headers $h `
  -ContentType "application/json" -Body '{"decision":"APPROVE","reason":"Winner A commit"}'

$beforeHash = (Invoke-RestMethod "http://127.0.0.1:8000/api/v1/state" -Headers $h).snapshot_hash

# Commit B -> must fail with HTTP 409 STALE_READ_SET (OCC_VERSION_MISMATCH) and unchanged hash
try {
  Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/v1/proposals/$($pB.proposal_id)/approve" -Headers $h `
    -ContentType "application/json" -Body '{"decision":"APPROVE","reason":"Stale B attempt"}'
} catch { $_.Exception.Response.StatusCode }

$afterHash = (Invoke-RestMethod "http://127.0.0.1:8000/api/v1/state" -Headers $h).snapshot_hash
"Unchanged hash: $($beforeHash -eq $afterHash)"
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/audit/verify-chain" -Headers $h
```

**macOS/Linux `curl` equivalent:**
```bash
curl -s -X POST "http://127.0.0.1:8000/api/v1/demo/reset?scenario_id=S-MATH-01" >/dev/null
PA=$(curl -s -X POST "http://127.0.0.1:8000/api/v1/recovery/proposals" | jq -r .proposal_id)
PB=$(curl -s -X POST "http://127.0.0.1:8000/api/v1/recovery/proposals" | jq -r .proposal_id)
curl -s -X POST "http://127.0.0.1:8000/api/v1/proposals/$PA/verify" >/dev/null
curl -s -X POST "http://127.0.0.1:8000/api/v1/proposals/$PB/verify" >/dev/null
curl -s -X POST "http://127.0.0.1:8000/api/v1/proposals/$PA/approve" -H "Content-Type: application/json" -d '{"decision":"APPROVE","reason":"Winner A commit"}' >/dev/null
curl -i -s -X POST "http://127.0.0.1:8000/api/v1/proposals/$PB/approve" -H "Content-Type: application/json" -d '{"decision":"APPROVE","reason":"Stale B attempt"}'
curl -s "http://127.0.0.1:8000/api/v1/audit/verify-chain" | jq .
```
