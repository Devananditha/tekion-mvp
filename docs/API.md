# API Contract

Base path: `/api/v1`. FastAPI's generated OpenAPI document is available at `/openapi.json`; interactive Swagger UI is `/docs`.

| Method | Route | Success | Key failure behavior |
|---|---|---|---|
| GET | `/state` | 200 snapshot + readiness | 403 unsupported tenant/rooftop |
| POST | `/readiness/evaluate` | 200 classifications | 403 unsupported scope |
| POST | `/events` | 200 event; duplicate is idempotent | 422 schema validation |
| POST | `/recovery/proposals` | 200 typed proposal | 422 if no eligible supplier/feasible result |
| POST | `/proposals/{id}/verify` | 200 C1–C7 evidence | 404 unknown proposal; 409 stale read-set |
| POST | `/proposals/{id}/approve` | 200 committed/rejected | 403 role; 409 stale/expired/invalid state; 422 verification failure |
| GET | `/replay/{scenario_id}` | 200 trace | 404 unknown scenario |
| GET | `/metrics` | 200 canonical synthetic ledger | 403 unsupported scope |
| POST | `/agent-arena/run` | 200 two-agent conflict proof | 422 if arena cannot construct plan |

## Demo request headers

- `X-Tenant-ID: tenant-demo`
- `X-Rooftop-ID: roof-demo`
- `X-Actor-ID: demo-manager`
- `X-Role: service_manager`

These headers are a local demo identity adapter, not a production identity mechanism. `PRAVEX_API_TOKEN` optionally requires a shared bearer token for a local shared demo.

## Approval request

```json
{"decision":"APPROVE","reason":"Reviewed the verified recovery plan."}
```

A rejection uses `decision: REJECT` and also requires a reason. Approval roles in the demo: `service_manager`, `fixed_ops_director`, `workshop_controller`.

## Stale behavior

If the proposal's state version or any versioned technician, bay or part in its read-set is no longer current, the Promise Kernel returns HTTP 409 with `STALE_READ_SET`. The stale path writes a rejection audit event only. It must not change operational state or create outbox effects.
