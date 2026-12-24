# Validate documentation

Use this runbook after changing `README.md`, `CONTRIBUTING.md`, `docs/architecture.md`, `docs/authoring-guide.md` or a runbook. The goal is to prove that a new member can follow the quickstart and checks from a clean checkout, not just from an existing developer environment.

## Procedure

1. Use Linux, macOS or WSL2 with the [README prerequisites](../../README.md): Git, GNU Make, Python 3.12, `uv`, Node 22, pnpm 11.20.0 and Docker Compose v2. Keep the checkout in the Linux filesystem when using WSL.
2. Clone the branch into a new directory. Do not reuse an existing `.venv`, `node_modules`, database volume or exported shell environment.
3. Follow the README quickstart from the repository root:

   ```bash
   cp .env.example .env
   # Edit .env and set independent local secrets; keep DATABASE_URL matching Compose.
   set -a
   source .env
   set +a
   make setup
   make db-up
   make db-migrate
   ```

4. Run the required checks with the same environment exported. Use a disposable local PostgreSQL database; database tests create and drop a temporary database, so the role needs `CREATEDB`.

   ```bash
   uv run python scripts/check_markdown_links.py
   uv run python scripts/check_rulebook.py
   # Once the Reading Rule Book (R-05) is merged, also run:
   # uv run python scripts/check_rulebook.py docs/rulebook/reading
   make lint test
   ```

5. Start `make dev-api` and `make dev-web` in separate terminals, then run the README health checks from a third terminal:

   ```bash
   curl -fsS http://localhost:8000/health
   curl -fsS http://localhost:8000/ready
   curl -fsS http://localhost:3000/ > /dev/null
   ```

6. Record the result in the pull request: tool versions, source commit, each command's exit status, test counts and any gap you fixed. Redact secrets. A successful run in an existing checkout is weak evidence; say so if that is all you have.

## Success criteria

- The link checker reports zero missing local targets, `uv run python scripts/check_rulebook.py` passes for the Listening Rule Book, and (once `docs/rulebook/reading/` lands via R-05) `uv run python scripts/check_rulebook.py docs/rulebook/reading` passes with zero errors for the Reading Rule Book.
- `.env.example` lists every documented environment variable (names only, including `READING_EXAM_SECONDS`, `READING_GRACE_SECONDS`, and `LLM_MODEL_VALIDATOR_ALT`), and Reading generation/review instructions link cleanly to [seed-library.md](seed-library.md) and [MASTER_CONTEXT_READING.md](../MASTER_CONTEXT_READING.md).
- `make lint test` exits 0: Ruff, formatting, mypy, pytest, ESLint, TypeScript and Vitest all pass.
- `/health` and `/ready` return `{"status":"ok"}`; the web server responds. A redirect from `/` is expected.
- Any documentation gap found during the run is fixed in the same pull request.

## Troubleshooting the validation itself

If `make db-migrate` reports `KeyError: 'DATABASE_URL'`, the environment was not exported; rerun `set -a`, `source .env`, `set +a` in that shell. If database tests fail to create a temporary database, grant `CREATEDB` to the local test role or use the Compose `ielts` superuser. On native Windows, long temporary paths can break audio tests; use a short disposable basetemp as described in the README. Do not delete a database volume merely to make a validation run pass.
