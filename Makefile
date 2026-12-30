.DEFAULT_GOAL := up
.PHONY: up migrate seed test lint typecheck down
DB_PORT ?= 55432
include .env
export DATABASE_URL := postgresql+psycopg://postgres:$(POSTGRES_PASSWORD)@127.0.0.1:$(DB_PORT)/market

up:
	docker compose up --build -d --wait
migrate:
	docker compose exec -T api alembic upgrade head
seed:
	docker compose exec -T api python -m market.seed
test:
	docker compose up -d --wait db
	uv run --locked python -m pytest --cov=market --cov-branch --cov-report=term-missing --cov-report=json --cov-fail-under=80
	uv run --locked python tests/coverage_gate.py
lint:
	uv run --locked ruff check .
	uv run --locked ruff format --check .
typecheck:
	uv run --locked mypy market
down:
	docker compose --profile collector down

.env:
	@umask 077; password=$$(openssl rand -hex 24) && echo "POSTGRES_PASSWORD=$$password" > .env

.PHONY: collect collect-demo watch stop-watch
collect:
	uv run --locked python -m market.collect
collect-demo:
	@set -e; temp=$$(mktemp -d); trap 'rm -rf "$$temp"' EXIT; \
	uv run --locked python examples/merchant/demo.py "$$temp/demo"; \
	uv run --locked python -m market.collect --folder "$$temp/demo"
watch:
	COLLECTOR_UID=$$(id -u) COLLECTOR_GID=$$(id -g) docker compose --profile collector up -d --build collector
stop-watch:
	docker compose --profile collector stop collector
