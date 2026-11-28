# PRAVEX Architecture

## System boundary

PRAVEX is a modular monolith and a decision/assurance overlay. The dealer DMS remains the system of record. This repository uses a synthetic adapter and local SQLite. No live ARC, APC, DMS, supplier or customer integration is present.

```mermaid
flowchart LR
  subgraph External[External / authoritative systems]
    DMS[Host DMS / ARC\nSystem of record]
    SUP[Approved supplier feeds\nFuture read scope]
    USERS[Service manager / parts coordinator\nworkshop controller / service advisor]
  end
  subgraph PRAVEX[PRAVEX modular monolith]
    API[FastAPI + Pydantic API]
    ING[Event intake + idempotency]
    STATE[Versioned state + readiness]
    REC[Supplier search + recovery planner]
    OPT[OR-Tools CP-SAT\nDeterministic fallback]
    VER[Independent C1–C7 verifier]
    KERNEL[Promise Kernel\nAdmit → Verify → Authorise → Revalidate → Commit]
    DB[(SQLite local demo\nPostgreSQL pilot target)]
    AUD[Audit + simulated outbox + replay]
    WEB[React / TypeScript Operations Hub]
  end
  USERS --> WEB --> API
  DMS -. future partner-approved read .-> ING
  SUP -. future partner-approved read .-> ING
  API --> ING --> STATE --> REC --> OPT
  OPT --> KERNEL
  KERNEL --> VER
  KERNEL --> DB
  DB --> AUD
  AUD --> API
```

## Module responsibilities

- `domain.models`: typed Pydantic request/response contracts and domain enums.
- `domain.scenario`: reproducible S-MATH-01 synthetic fixture and snapshot hashing.
- `services.readiness`: rule-based readiness classification.
- `services.recovery`: supplier eligibility, Pareto filtering, deterministic branch-and-bound selection, CP-SAT assignment/scheduling and fallback.
- `services.verifier`: separate implementation of C1–C7, including sweep-line interval checks.
- `services.store`: SQLite persistence, idempotency, audit, read-set guarded commit and local simulated outbox.
- `main`: versioned API orchestration and role-policy demo adapter.
- `frontend`: Operations Hub screens and API-driven user actions.

## Critical trust boundary

The optimiser returns typed actions only. It cannot authorise or commit. The Promise Kernel independently reconstructs and checks the candidate, requires a human approval reason, revalidates the versioned read-set under `BEGIN IMMEDIATE`, and commits schedule state, audit and simulated outbox intent in one SQLite transaction. A stale read-set writes a rejection audit record only; it does not modify operational state or create an outbox event.

## Concurrency

The current local store serialises commit attempts with SQLite `BEGIN IMMEDIATE`. Every event ingestion and successful commit advances the rooftop state version. Proposals carry state version plus technician, bay and part entity versions. This is suitable for the synthetic single-rooftop demonstration, not a substitute for a PostgreSQL multi-tenant concurrency design.
