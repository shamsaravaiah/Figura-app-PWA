.PHONY: up down migrate api worker test keys

up:
	docker compose up -d postgres redis azurite

down:
	docker compose down

keys:
	python scripts/gen_jwt_keys.py

migrate:
	alembic upgrade head

api:
	uvicorn app.main:app --reload --port 8000

worker:
	python -m app.worker

test:
	pytest -q

seed:
	python scripts/seed_generic_charts.py
