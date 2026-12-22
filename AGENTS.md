# AGENTS.md: rules for coding agents in this repository

Project: Agentic IELTS. Modules: **Listening** (done) and **Reading** (in progress). FastAPI + PostgreSQL + LangGraph backend, Next.js frontend.

## Read first
1. `docs/MASTER_CONTEXT.md` is the architecture, contracts and rules of the platform and of Listening. It wins over any other document for shared platform rules.
2. Reading tasks (`R-xx`) also read `docs/MASTER_CONTEXT_READING.md`. It wins for Reading-specific topics.
3. Your task prompt: `prompts/L-xx.md` or `prompts/R-xx.md` (the same text is pasted in the GitHub issue).
4. `docs/rulebook/` (Listening) or `docs/rulebook/reading/` when your task touches question writing or marking.

## Commands
- `make setup` install everything, `make db-up` start PostgreSQL, `make db-migrate` apply migrations
- `make dev-api` / `make dev-web` run services
- `make lint` / `make test` must pass before you finish
- `make openapi` regenerate `docs/api/openapi.json` after API changes, `make gen-api` regenerate the web client
- `make schema` regenerate JSON Schema after schema changes
- `./scripts/reading/start_task.sh R-xx` create your task branch from the latest `dev`

## Branches and pull requests
- Branch from `dev` (`feat/L-xx-short-name` or `feat/R-xx-short-name`). Every PR targets `dev`, never `main`.
- Never push, merge or open a PR to `main`. Only the PM merges `dev` into `main`.
- Never force-push to `dev` or `main`.
- PR title `[R-xx] Task title`. Link the issue with `Refs #<n>`. Use `Closes #<n>` only when every acceptance criterion of the task is met and tested.
- Generated files (`docs/api/openapi.json`, `docs/schemas/*.json`, `apps/web/src/lib/api/*`, lock files) are never hand-merged. After a rebase conflict regenerate them (`make openapi`, `make schema`, `make gen-api`).

## Non-negotiable rules
- Marking, scoring and band estimation are deterministic code. Never call an LLM there.
- Do not leak `correct_answer`, `accepted_answers`, `evidence`, `distractor_note` before an attempt is submitted.
- Contracts (schemas, OpenAPI, migrations, both MASTER_CONTEXT files, Rule Books) are changed only in a PR labelled `contract-change`.
- Stay inside your task's file scope. Do not invent API fields, enum values or columns.
- Every LLM output is a validated Pydantic object. Tests use `FakeLLMClient`, never a real provider.
- Reading must not change Listening behaviour: all existing Listening tests stay green.
- All passages, questions and prompts are original. Never copy text from Cambridge or any official IELTS material.
- No secrets in git. No new dependency unless the task requires it.
- Add tests with every change. Keep diffs small.

## Style
- Python 3.12, type hints everywhere, `ruff` + `mypy`. Functions small and pure where possible.
- TypeScript `strict`, no `any`, generated API client only (never hand-written API types).
- Commit messages: `R-22: short imperative summary` (or `L-22:` for Listening).

## When unsure
Choose the most conservative option, record it under "Assumptions" in the PR, and keep going. If blocked, stop at a safe, working state and say exactly what is blocked.
