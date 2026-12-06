.PHONY: bench-dev evidence confidence-eval hub hub-build e2e install up down migrate verify test-fast test-int test-pg bench bench-legacy pilot intake-eval import-eval demo golden token audit-verify clean

PG_OWNER ?= postgresql+psycopg://pravex:pravex_dev_secret@localhost:5432/pravex
PG_APP   ?= postgresql+psycopg://pravex_app:pravex_app_dev@localhost:5432/pravex

install:
	pip install -e ".[test]" && cd frontend && npm ci

up:            ## Postgres + migrations (owner) + API and worker (restricted role) + frontend
	docker compose up -d --build

down:
	docker compose down -v

migrate:
	PRAVEX_MIGRATION_DATABASE_URL=$(PG_OWNER) alembic -c backend/alembic.ini upgrade head

verify:        ## every release gate
	bash scripts/verify_all.sh

test-fast:
	pytest tests/unit tests/property tests/adversarial -q

test-int:
	pytest tests/integration tests/concurrency -q

test-pg:       ## full suite on Postgres as the restricted role (RLS enforced)
	PRAVEX_DATABASE_URL=$(PG_APP) pytest -q

bench:         ## fair, paired benchmark on holdout days (writes docs/benchmark_results.json)
	PYTHONPATH=backend:. python benchmarks/fair_benchmark.py --seeds 8 --start-seed 2000 --out docs/benchmark_results.json

bench-dev:     ## the same benchmark on the development days used for tuning (writes docs/benchmark_dev.json)
	PYTHONPATH=backend:. python benchmarks/fair_benchmark.py --seeds 8 --start-seed 1000 --out docs/benchmark_dev.json

evidence:      ## rebuild EVIDENCE.md, SCORECARD.md and TEST_REPORT.md from the result files
	PYTHONPATH=backend:. python benchmarks/build_evidence.py && PYTHONPATH=backend:. python benchmarks/build_test_report.py

bench-legacy:  ## older single-scenario benchmark; see docs/EVIDENCE.md for why the fair benchmark replaced it
	PYTHONPATH=backend python benchmarks/run.py --seeds 30

pilot:         ## simulated 4-week, 3-rooftop shadow pilot (writes docs/shadow_pilot_results.json)
	PYTHONPATH=backend python benchmarks/shadow_pilot.py --weeks 4

confidence-eval:  ## Promise Confidence vs a different reality model, default and calibrated (writes docs/confidence_results.json)
	PYTHONPATH=backend python benchmarks/confidence_eval.py --seeds 6

intake-eval:
	PYTHONPATH=backend python benchmarks/intake_eval.py --split all --adversarial --json docs/intake_results.json

import-eval:   ## score the repair-order importer on every generated and hand-written export set
	PYTHONPATH=backend:. python benchmarks/import_eval.py --split all --files 60

demo:          ## <60 s Agent Arena + adversarial rejection transcript
	PYTHONPATH=backend python scripts/arena_demo.py

golden:        ## HTTP golden path against a running API (make up first)
	PYTHONPATH=backend python scripts/golden_path.py --base-url http://localhost:8000

token:         ## print a dev JWT for a service manager
	PYTHONPATH=backend python scripts/mint_dev_token.py --role service_manager

audit-verify:
	PYTHONPATH=backend python -m pravex.kernel.cli audit verify --tenant tenant-demo --rooftop roof-demo

hub-build:     ## build the Operations Hub (frontend/dist)
	cd frontend && npm ci && npm run build

hub:           ## one process: API + built hub on http://127.0.0.1:8000 (SQLite, synthetic demo data)
	cd backend && PRAVEX_ENV=dev PRAVEX_WEB_DIST=../frontend/dist PRAVEX_DATABASE_URL=sqlite:///../pravex_hub.db uvicorn pravex.api.app:create_app --factory --host 127.0.0.1 --port 8000

e2e:           ## browser end-to-end click path against the real API (needs hub-build + Chrome)
	PRAVEX_E2E=1 pytest tests/e2e -q

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage pravex.db*
