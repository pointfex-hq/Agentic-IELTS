# Agentic IELTS — Listening

FastAPI, PostgreSQL and Next.js provide Listening exams and practice. Offline AI generates content for human approval. Grading and band estimates are deterministic.

```mermaid
flowchart LR
  Rules[Rule Book] --> Pipeline[Offline LangGraph factory]
  Pipeline --> Validation[Evidence and solver checks]
  Validation --> Review[Human approval]
  Review --> DB[(Question bank)]
  Web[Next.js] --> API[FastAPI]
  API --> DB
  API --> Grade[Deterministic grading]
  Grade --> Feedback[Post-submit AI feedback]
```

This depicts [MASTER_CONTEXT §3](docs/MASTER_CONTEXT.md). See [architecture](docs/architecture.md) and [authoring availability](docs/authoring-guide.md).

## Quickstart

Use Bash on Linux, macOS or WSL2 with Git, GNU Make, Python 3.12, uv, Node 22, pnpm 11.20.0 and Docker Compose v2. For Docker Desktop, enable integration with your WSL distribution; alternatively, run a Docker Engine inside WSL. Verify `docker info` and `docker compose version` before setup. Keep the checkout in the Linux filesystem (for example `~/agentic-ielts`) when using WSL. Make targets use POSIX syntax, not native PowerShell. Obtain the clone URL from your team and clone the repository.

From the repository root:

```bash
cp .env.example .env
# Edit .env: replace change-me secrets independently; set EXAM_REVIEW_SECONDS=120.
# Retain the local DATABASE_URL matching docker-compose.yml.
set -a
source .env
set +a
make setup
make db-up
make db-migrate
make dev-api
```

Only source your own trusted, shell-compatible environment file; quote values containing spaces. Copying `.env` alone does not export settings to the application. In a second terminal, export the same environment and run `make dev-web`. Open `http://localhost:3000`; API documentation is at `http://localhost:8000/docs`.

Verify from another terminal:

```bash
curl -fsS http://localhost:8000/health
curl -fsS http://localhost:8000/ready
curl -fsS http://localhost:3000/ > /dev/null
```

The development `/ready` endpoint is a static response; successful migrations are the database check in this quickstart. The deployment wrapper in `infra/asgi.py` performs database and migration-head readiness checks.

A fresh database has an empty catalog. For a disposable development dataset, read [E2E instructions](apps/web/e2e/README.md) and use `make seed-e2e`. Fixtures are not editorially approved production content. Tests use fake LLM clients and need no real provider keys.

## Environment names

See [.env.example](.env.example) and MASTER_CONTEXT §13. Never commit credentials.

| Purpose | Names |
|---|---|
| Database/auth | `DATABASE_URL`, `JWT_SECRET`, `ADMIN_API_KEY` |
| Audio | `AUDIO_STORE`, `AUDIO_URL_SECRET`, `S3_ENDPOINT`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY` |
| LLM | `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL_GENERATOR`, `LLM_MODEL_VALIDATOR`, `LLM_MODEL_EXPLAINER`, `LLM_DAILY_BUDGET_USD` |
| Speech | `TTS_PROVIDER`, `TTS_API_KEY`, `ASR_PROVIDER`, `ASR_API_KEY` |
| Tracing | `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` |
| Product | `EXAM_REVIEW_SECONDS`, `FEEDBACK_DEFAULT_LANG` |
| Ingress | `CORS_ORIGINS`, `TRUSTED_PROXIES` |
| Web proxy | `API_BASE_URL` (default `http://localhost:8000`) |

Optional provider names do not imply every provider integration is implemented. Keep provider settings unset for local tests. Secrets must never use `NEXT_PUBLIC_*` names.

## Commands

| Command | Purpose |
|---|---|
| `make setup` | Install workspace and web dependencies |
| `make db-up` / `make db-down` | Start/stop PostgreSQL; retain volume |
| `make db-migrate` | Apply migrations |
| `make dev-api` / `make dev-web` | Run servers in separate terminals |
| `make lint test` | Lint, type checks and tests |
| `make openapi` / `make gen-api` / `make schema` | Regenerate API, client and schemas |
| `uv run python scripts/check_markdown_links.py` | Check local Markdown targets |

## Troubleshooting

Connection refused: check `docker compose ps`, port 5432 and exported `DATABASE_URL`. Missing tables: run migrations on that same database. Make shell errors: use Bash/WSL. Web proxy failures: check backend health and `API_BASE_URL`; container localhost is the container itself. Invalid integer settings: set `EXAM_REVIEW_SECONDS=120`. Missing dependencies: rerun setup with the specified tool versions. Do not delete database volumes for routine startup failures.

Before tests, export `DATABASE_URL` in the test terminal too. Use a disposable local PostgreSQL database: tests apply migrations and readiness tests create/drop a temporary database, so the local test role needs CREATEDB. Do not run them against shared or production data. On native Windows, long sandbox temporary paths can cause audio tests to raise `FileNotFoundError`; use a new short disposable directory, for example `pytest --basetemp=var/l49-test-tmp`. Pytest clears its basetemp directory, so never point it at files you need to keep. The supported quickstart remains Bash/WSL.

Read [contributing](CONTRIBUTING.md), [authoring](docs/authoring-guide.md), [deploy](docs/runbooks/deploy.md), [rollback](docs/runbooks/rollback.md), [secret rotation](docs/runbooks/rotate-secrets.md), [API regeneration](docs/runbooks/regenerate-api.md), [restore](docs/runbooks/restore-database.md) and [documentation validation](docs/runbooks/validate-docs.md).
