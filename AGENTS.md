# AGENTS.md: rules for coding agents in this repository

Project: Agentic IELTS, Listening module (FastAPI + PostgreSQL + LangGraph backend, Next.js frontend).

## Read first
1. `docs/MASTER_CONTEXT.md` is the architecture, contracts and rules. It wins over any other document.
2. Your task prompt (`prompts/L-xx.md`, also pasted in the GitHub issue).
3. `docs/rulebook/` when your task touches question writing or marking.

## Commands
- `make setup` install everything, `make db-up` start PostgreSQL, `make db-migrate` apply migrations
- `make dev-api` / `make dev-web` run services
- `make lint` / `make test` must pass before you finish
- `make openapi` regenerate `docs/api/openapi.json` after API changes, `make gen-api` regenerate the web client
- `make schema` regenerate JSON Schema after schema changes

## Branches and pull requests
- Branch from `dev` (`feat/L-xx-short-name`). Every PR targets `dev`, never `main`.
- Never push, merge or open a PR to `main`. Only the PM merges `dev` into `main`.
- Never force-push to `dev` or `main`.

## Non-negotiable rules
- Marking, scoring and band estimation are deterministic code. Never call an LLM there.
- Do not leak `correct_answer`, `accepted_answers`, `evidence` before an attempt is submitted.
- Contracts (schemas, OpenAPI, migrations, MASTER_CONTEXT, Rule Book) are changed only in a PR labelled `contract-change`.
- Stay inside your task's file scope. Do not invent API fields, enum values or columns.
- Every LLM output is a validated Pydantic object. Tests use `FakeLLMClient`, never a real provider.
- No secrets in git. No new dependency unless the task requires it.
- Add tests with every change. Keep diffs small.

## Style
- Python 3.12, type hints everywhere, `ruff` + `mypy`. Functions small and pure where possible.
- TypeScript `strict`, no `any`, generated API client only (never hand-written API types).
- Commit messages: `L-22: short imperative summary`.

## When unsure
Choose the most conservative option, record it under "Assumptions" in the PR, and keep going. If blocked, stop at a safe, working state and say exactly what is blocked.
