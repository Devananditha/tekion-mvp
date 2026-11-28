.PHONY: test api web

test:
	cd backend && pytest

api:
	uvicorn app.main:app --app-dir backend --reload --port 8000

web:
	cd frontend && npm run dev
