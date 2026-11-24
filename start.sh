#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
if [ ! -f .env ] && [ -f .env.example ]; then cp .env.example .env; fi
if [ ! -f frontend/.env ] && [ -f frontend/.env.example ]; then cp frontend/.env.example frontend/.env; fi
if [ ! -d .venv ]; then python3 -m venv .venv; fi
source .venv/bin/activate
if ! python -c "import fastapi, uvicorn, pydantic, ortools, pytest, httpx, setuptools, wheel, app.main" 2>/dev/null; then
  python -m pip install -r backend/requirements.txt
  python -m pip install --no-build-isolation --no-deps -e backend
fi
if [ ! -d frontend/node_modules ]; then
  (cd frontend && if [ -f package-lock.json ]; then npm ci; else npm install; fi)
fi
(cd frontend && npm run dev -- --host 0.0.0.0) &
FRONTEND_PID=$!
trap 'kill "$FRONTEND_PID" 2>/dev/null || true' EXIT
uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000 --reload
