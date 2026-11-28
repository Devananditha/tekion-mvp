# Changelog

## 0.1.0 — P0 Hardening & Integrated Synthetic Build

- Pinned all Python (`backend/requirements.txt`, `backend/pyproject.toml`) and Node (`frontend/package.json`, `frontend/package-lock.json`) dependencies, fixed setuptools package discovery (`app*`), and hardened `start.ps1` / `start.sh` single-command startup.
- Implemented `P²` streaming quantile estimation + Welford online moments (`services/eta_stats.py`) with conservative prior fallback.
- Reconciled all metrics through one unified decision ledger (`services/ledger.py`), driving `recovery.py`, `/api/v1/metrics`, `/api/v1/replay/S-MATH-01`, and the Operations Hub UI.
- Fixed CP-SAT `"general"` → `"standard"` bay capability rule, 5-minute integer ticks, immobilised bay locking, and strict 4-tier lexicographic objective ordering (`CP_SAT_OPTIMAL` verified with OR-Tools).
- Hardened independent `C1–C7` verifier (`O(N log N)` event sweep-line + server-side snapshot reconstruction) and Promise Kernel (`Admit → Verify → Authorise → Revalidate → Commit → Replay`, entity-level OCC across all 6 entity groups, 3 typed simulated outbox intents, and approval idempotency).
- Expanded pytest suite covering individual `C1–C7` violations, OCC stale aborts, atomic fault rollback, idempotency, and cross-tenant/rooftop denials, and verified `npm run build`.
