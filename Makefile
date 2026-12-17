# Agentic IELTS - Listening module. Run `make help` for a list of targets.

PY_PROJECTS := libs/core apps/api apps/pipeline apps/review
WEB := apps/web

.DEFAULT_GOAL := help
.PHONY: help setup db-up db-down db-migrate dev-api dev-web lint lint-py lint-web test test-py test-web eval openapi schema gen-api seed-e2e

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

setup: ## Install Python (uv) and web (pnpm) dependencies
	uv sync --all-packages
	pnpm -C $(WEB) install --frozen-lockfile

db-up: ## Start PostgreSQL (docker compose) and wait until healthy
	docker compose up -d --wait db

db-down: ## Stop PostgreSQL (data volume is kept)
	docker compose down

db-migrate: ## Apply database migrations
	uv run alembic -c apps/api/alembic.ini upgrade head

dev-api: ## Run the FastAPI service with reload on :8000
	cd apps/api && uv run uvicorn app.main:app --no-proxy-headers --reload --port 8000

dev-web: ## Run the Next.js dev server on :3000
	pnpm -C $(WEB) dev

lint: lint-py lint-web ## Run all linters and type checks

lint-py:
	uv run ruff check .
	uv run ruff format --check .
	@for p in $(PY_PROJECTS); do echo "mypy $$p"; uv run mypy $$p || exit 1; done

lint-web:
	pnpm -C $(WEB) lint
	pnpm -C $(WEB) typecheck

test: test-py test-web ## Run all tests

test-py:
	uv run pytest

test-web:
	pnpm -C $(WEB) test

eval: ## Run LLM evaluation harness in deterministic --fake mode and regenerate docs/reports/llm-evals.md
	PYTHONPATH=apps/pipeline uv run python -m evals --fake --json-out var/evals/llm-evals.json --md-out docs/reports/llm-evals.md

openapi: ## Regenerate docs/api/openapi.json
	@mkdir -p docs/api
	PYTHONPATH=apps/api uv run python -m app.main > docs/api/openapi.json.tmp && mv docs/api/openapi.json.tmp docs/api/openapi.json

schema: ## Regenerate JSON Schema in docs/schemas/
	uv run python scripts/export_schemas.py

gen-api: ## Regenerate the typed web API client from OpenAPI
	pnpm -C $(WEB) gen:api

seed-e2e: ## Seed the local Playwright Listening fixture
	uv run python scripts/seed_e2e.py
