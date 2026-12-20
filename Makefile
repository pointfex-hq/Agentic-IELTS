# Agentic IELTS - Listening module. Run `make help` for a list of targets.

PY_PROJECTS := libs/core apps/api apps/pipeline apps/review
WEB := apps/web
BETA := docker compose --env-file .env -f docker-compose.yml -f infra/compose.beta.yml

.DEFAULT_GOAL := help
.PHONY: help setup db-up db-down db-migrate dev-api dev-web lint lint-py lint-web test test-py test-web eval openapi schema gen-api seed-e2e env-secrets beta-up beta-share beta-stop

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

env-secrets: ## Replace the change-me secrets in .env with random values
	@for name in JWT_SECRET ADMIN_API_KEY AUDIO_URL_SECRET; do \
		if grep -q "^$$name=change-me$$" .env; then \
			sed -i "s/^$$name=change-me$$/$$name=$$(openssl rand -hex 32)/" .env && echo "$$name set"; \
		fi; \
	done

beta-up: ## Build and start the bug-bash stack on http://localhost:3000
	@mkdir -p var/audio
	$(BETA) up -d --build --wait db api web

beta-share: beta-up ## Also open a temporary public HTTPS address for the team
	$(BETA) --profile share up -d tunnel
	@for i in $$(seq 30); do \
		url=$$($(BETA) --profile share logs tunnel 2>&1 | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' | grep -v '//api\.' | tail -1); \
		if [ -n "$$url" ]; then echo "Share this address: $$url"; exit 0; fi; \
		sleep 1; \
	done; echo "No address yet. See: $(BETA) --profile share logs tunnel" >&2; exit 1

beta-stop: ## Stop the bug-bash stack and its public address (the database keeps running)
	$(BETA) --profile share stop tunnel web api
