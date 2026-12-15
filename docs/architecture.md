# Architecture

[MASTER_CONTEXT](MASTER_CONTEXT.md) is authoritative. This overview explains boundaries without redefining contracts.

The offline factory (§3, §9) prepares scripts, audio and transcripts, generates questions, verifies evidence and runs a solver using the real grader. Human approval gates publication. The Streamlit review tool is available; the batch generation CLI (L-17) is not merged yet. See [authoring](authoring-guide.md) for the current workflow and remaining gate.

The online path (§7, §12) routes Next.js requests through server proxy handlers to FastAPI. PostgreSQL stores tests, attempts and answers. The server controls deadlines and audio access. Public responses exclude keys and evidence before submission. Submission locks answers and grades deterministically; explanations follow in background work (§8, §11, §13).

`apps/api` serves HTTP; `apps/web` renders learners' pages; `apps/pipeline` holds offline nodes; `libs/core` owns shared schemas, persistence and grading. Apps can import core; core cannot import apps, and API and pipeline cannot import each other (§2).

Pydantic schemas drive OpenAPI and the generated TypeScript client. Never hand-edit generated client types. See [regeneration](runbooks/regenerate-api.md). Tests use fake LLM responses and real PostgreSQL for database tests (§14). Contract ownership is defined in §15.
