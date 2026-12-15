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

- The link checker reports zero missing local targets.
- `make lint test` exits 0: Ruff, formatting, mypy, pytest, ESLint, TypeScript and Vitest all pass.
- `/health` and `/ready` return `{"status":"ok"}`; the web server responds. A redirect from `/` is expected.
- Any documentation gap found during the run is fixed in the same pull request.

## Run record: 2026-12-15

Environment: clean WSL2 Ubuntu 24.04.5 LTS checkout at `/root/l49-clean`, created with `git clone` from the branch. No pre-existing virtual environment, `node_modules`, PostgreSQL volume or exported project variables were reused.

Versions: GNU Make 4.3, Python 3.12.3, Node v22.24.0, pnpm 11.20.0, uv 0.13.15, Docker 29.1.3, Docker Compose 2.40.3.

Source: `385cdb7949ee8ff3f5a9fdc587fd1be95479ddd3`, the documentation commit under test. This run record and later commits in the pull request are documentation-only; application code is unchanged.

| Step | Result |
|---|---|
| `make setup` | Exit 0; `uv sync --all-packages` and `pnpm install --frozen-lockfile` succeeded |
| `make db-up` | Exit 0; `l49-clean-db-1` reached `healthy` |
| `make db-migrate` | Exit 0 |
| `uv run python scripts/check_markdown_links.py` | Exit 0; `Markdown local link check: 0 error(s)` |
| `make lint test` | Exit 0; Ruff and formatting clean, mypy clean for all four projects, pytest **894 passed**, Vitest **89 passed** |
| `/health`, `/ready` | Both returned `{"status":"ok"}` |
| Web root | Responded with HTTP 307 (expected redirect) |

The run found one real documentation defect: the README and contributor checklist used `python`, which is absent on a clean Ubuntu install. They now use `uv run python`, matching CI. The runbook commands above reflect the verified sequence.

## Troubleshooting the validation itself

If `make db-migrate` reports `KeyError: 'DATABASE_URL'`, the environment was not exported; rerun `set -a`, `source .env`, `set +a` in that shell. If database tests fail to create a temporary database, grant `CREATEDB` to the local test role or use the Compose `ielts` superuser. On native Windows, long temporary paths can break audio tests; use a short disposable basetemp as described in the README. Do not delete a database volume merely to make a validation run pass.
