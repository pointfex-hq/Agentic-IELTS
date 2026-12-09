# Listening Agent Kit

Everything the team needs to build the Agentic IELTS Listening module with coding agents.

## Quickstart

Prerequisites: `git`, `make`, [uv](https://docs.astral.sh/uv/), Node 22 + [pnpm](https://pnpm.io/), Docker (with Compose).

```bash
git clone <repo-url> && cd <repo>
cp .env.example .env     # then fill in values locally; never commit .env
make setup               # uv sync (Python 3.12 workspace) + pnpm install (apps/web)
make db-up               # PostgreSQL 16 + pgvector on localhost:5432
make dev-api             # FastAPI on http://localhost:8000
make dev-web             # Next.js on http://localhost:3000 (second terminal)
```

Before pushing: `make lint test`. Run `make help` for all targets.

Environment variables (names only; see `.env.example` and docs/MASTER_CONTEXT.md §13):
`DATABASE_URL`, `JWT_SECRET`, `ADMIN_API_KEY`, `AUDIO_STORE`, `S3_ENDPOINT`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `AUDIO_URL_SECRET`, `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL_GENERATOR`, `LLM_MODEL_VALIDATOR`, `LLM_MODEL_EXPLAINER`, `LLM_DAILY_BUDGET_USD`, `TTS_PROVIDER`, `TTS_API_KEY`, `ASR_PROVIDER`, `ASR_API_KEY`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`, `EXAM_REVIEW_SECONDS`, `FEEDBACK_DEFAULT_LANG`.

## Contents
- `AGENTS.md` : short rules every coding agent reads first (put in repo root)
- `docs/MASTER_CONTEXT.md` : the master prompt: full end-to-end architecture, contracts, rules (put in `docs/`)
- `.github/CODEOWNERS` : replace @A..@E with real GitHub usernames
- `prompts/L-01.md ... L-50.md` : one ready-to-use agent prompt per WBS task
- `listening_wbs_tasks.tsv` : the WBS (50 tasks: 100 hours of agent-assisted work in a 3-day sprint D1-D3, plus 13.5 h of Stretch tasks) used by the issue script
- `create_issues.sh` : creates one GitHub issue per task (one milestone, label `day: D1/D2/D3/stretch`), with the task prompt inside the issue body
- `gen/` : sources that generate the prompts (edit `prompts_part*.py` or `wbs_data.py`, then `python3 gen/build_prompts.py`)

## Install
1. Copy `AGENTS.md`, `docs/`, `.github/`, `prompts/` into the repo root and commit to `main`.
2. Edit `GH_USER` in `create_issues.sh` (real usernames), then dry run:
   `REPO=org/repo ./create_issues.sh` and, when the output looks right, `REPO=org/repo DRY_RUN=0 ./create_issues.sh`
   (needs `gh auth login`; run it from the kit folder or set `PROMPTS=` and `TSV=`).

## Use (per task)
1. Open your issue, copy the "Agent prompt" block (or `prompts/L-xx.md`).
2. Start the coding agent in the repo, paste the prompt. It reads AGENTS.md and MASTER_CONTEXT.md by itself.
3. Make it write a plan first, check the plan stays inside the listed files, then let it code.
4. Run `make lint test`, read the whole diff, use the review checklist at the end of the prompt, open the PR.

If the architecture changes, edit `docs/MASTER_CONTEXT.md` first (lead only), then regenerate prompts.

## Plan (one sprint, 3 days)
- D1: foundation and contracts (schema, DB, OpenAPI, grading engine, app shell, TTS/script prompts). D2: pipelines, session API, UI renderers, review tool. D3: seed content, feedback, e2e, bug bash.
- Stretch tasks (ASR, audio QA, progress, recommender, calibration) are done only if the team is ahead.
- Critical path: L-13 -> L-08 -> L-11 -> L-14 -> L-15 -> L-16 -> L-17 -> L-19 -> L-20. Protect it first.
