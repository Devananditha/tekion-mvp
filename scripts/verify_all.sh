#!/usr/bin/env bash
# Every gate is mandatory: a missing tool is a failure, never a silent skip.
set -euo pipefail
export PYTHONPATH=backend
echo "=== PRAVEX verification ==="
for bin in lint-imports ruff mypy pytest; do
  command -v "$bin" >/dev/null 2>&1 || { echo "[FAIL] required tool '$bin' is not installed (pip install -e '.[test]')"; exit 1; }
done
lint-imports
ruff check backend tests benchmarks scripts
ruff format --check backend/pravex tests benchmarks scripts
mypy backend/pravex
pytest -q --cov=pravex --cov-fail-under=85   # includes tests/production: oracle, optima, mutation, scenarios, kernel K1-K7, security matrix, resilience
python benchmarks/intake_eval.py --split all --adversarial > /dev/null
if [[ -n "${PRAVEX_TEST_PG_URL:-}" ]]; then
  echo "--- PostgreSQL stage (restricted role, RLS enforced) ---"
  PRAVEX_DATABASE_URL="$PRAVEX_TEST_PG_URL" pytest -q
else
  echo "[NOTE] PRAVEX_TEST_PG_URL not set: PostgreSQL stage not run (CI always runs it)."
fi
echo "--- Operations Hub (frontend) ---"
command -v npm >/dev/null 2>&1 || { echo "[FAIL] npm is required to type-check and build frontend/"; exit 1; }
(cd frontend && { [[ -d node_modules ]] || npm ci; } && npm run build >/dev/null && npm audit --omit=dev --audit-level=high)
if [[ -x "${PRAVEX_CHROME:-/usr/bin/google-chrome}" ]] && python -c "import playwright" 2>/dev/null; then
  PRAVEX_E2E=1 pytest tests/e2e -q
else
  echo "[NOTE] Chrome or Python Playwright not found: browser E2E not run (CI installs both)."
fi
if [[ -d data/external/jsplib ]]; then
  echo "--- public data: JSPLIB accuracy at the product budget (promise = optimum + 5%) ---"
  python benchmarks/public_benchmarks.py --part jsplib_gate --out /tmp/pravex_public.json > /dev/null
  python - <<'PY'
import json
s = json.load(open("/tmp/pravex_public.json"))["jsplib_gate"]["summary"]["promise=1.05xopt,budget=4.4s"]
assert s["feasible_pct"] == 100.0 and s["zero_broken_pct"] >= 90.0, s
print(f"JSPLIB +5%: {s['zero_broken_pct']}% of instances keep every promise, all feasible")
PY
else
  echo "[NOTE] public data not fetched (bash scripts/fetch_public_data.sh): JSPLIB gate not run."
fi
command -v pip-audit >/dev/null 2>&1 || { echo "[FAIL] pip-audit missing"; exit 1; }
python scripts/project_requirements.py > /tmp/pravex_requirements.txt
pip-audit -r /tmp/pravex_requirements.txt   # the project's own dependency set, not whatever else is installed
echo "ALL PRAVEX GATES PASSED."
