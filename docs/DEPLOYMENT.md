# Deployment Guide

## Local development

See the root README. Backend runs on port 8000; frontend runs on port 5173. The first backend launch creates `data/pravex.db` and seeds the synthetic fixture.

## Docker Compose

`docker compose up --build` starts the API, local SQLite volume and built frontend. The frontend's `VITE_API_BASE_URL` is a build-time value; set it to the browser-reachable API origin for non-local deployment.

## Production target (not deployed)

- Frontend: Vercel or equivalent static hosting.
- API: Render or equivalent container hosting.
- Database: managed PostgreSQL.
- Optional telemetry: OpenTelemetry collector and an approved observability backend.

Before deployment, confirm the chosen provider's India region availability, data residency, latency, backups, subprocess networking, secrets support, cost and contractual terms. No provider region is assumed approved by this repository.

## Release gates

1. Clean install and repeatable build.
2. Full backend tests and CP-SAT runtime tests.
3. Frontend typecheck/build and Playwright golden path.
4. Security and tenant-isolation review.
5. PostgreSQL migrations, backups and restore validation.
6. Partner-approved read-only integration scope.
7. Shadow-mode pilot with no write-back.
8. Explicit approval for any controlled write-back action types.
