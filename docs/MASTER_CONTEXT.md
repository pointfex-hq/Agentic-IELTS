# Agentic IELTS: Listening Module. Master Context

> Every coding agent and every human contributor reads this file before touching code.
> Task prompts (`prompts/L-xx.md`) refer to sections of this file as `§n`.
> If a task prompt and this file disagree, this file wins. Report the mismatch in your PR.

---

## §0 How to use this document

**Humans**
1. Open your GitHub issue `[L-xx]`. It contains your task prompt.
2. Give the coding agent (Claude Code, Cursor, Copilot agent, etc.) these two things: `AGENTS.md` (usually auto-loaded) and the task prompt. Tell it: "Read docs/MASTER_CONTEXT.md first."
3. Review the diff yourself. Run `make lint test`. Never merge code you do not understand; ask in the PR.
4. If the agent says a contract is missing, do not let it invent one. Ask the contract owner (§15).

**Agents**: follow §16.

---

## §1 Product and scope

**Product**: Agentic IELTS, an AI-driven IELTS preparation platform. This repository part covers the **Listening module** only.

**What the module does, end to end**
1. *Offline (content factory)*: an LLM writes scripts, TTS turns them into audio, an LLM writes questions and answer keys with evidence timestamps, a second LLM validates them, a human approves. Result: a **Question Bank** of approved tests (4 sections x 10 questions).
2. *Online (learner)*: the learner takes a test in **exam mode** or **practice mode**. Answers are autosaved, graded by **deterministic code**, converted to an **estimated band**. After submit, an LLM explains each mistake using the transcript and evidence, mistakes are tagged, progress is tracked, next practice is recommended.

**Hard principles**
- P1. Marking is deterministic code. An LLM never decides a mark or a band.
- P2. Heavy LLM work is offline. The only LLM calls in the learner path are feedback (after submit), error tagging fallback and a recommendation tip.
- P3. Correct answers, accepted answers and evidence never leave the API before the attempt is submitted (§13).
- P4. The Question Bank schema (§6) is the single source of truth, defined once in Python (Pydantic) and propagated to OpenAPI and TypeScript.
- P5. Every LLM output is structured (Pydantic) and every quote is verified by code against the transcript.

**Non-goals (v1)**: Reading, Writing, Speaking modules; payments; teacher dashboards; native mobile apps; Graph RAG (see §10).

---

## §2 Tech stack and repository layout

| Layer | Choice |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 (typed), Alembic |
| Database | PostgreSQL 16 (optional `pgvector` extension later) |
| AI orchestration | LangGraph (content pipeline), plain Python functions elsewhere |
| LLM access | one wrapper in `libs/core` (§10), provider set by env |
| Frontend | Next.js (App Router), TypeScript strict, Tailwind, TanStack Query |
| API client | generated from OpenAPI with `openapi-typescript` + `openapi-fetch` |
| Review tool | Streamlit (internal) |
| Tooling | `uv` (Python workspace), `pnpm` (web), `ruff`, `mypy`, `pytest`, `vitest`, `playwright`, Docker Compose, GitHub Actions |

```
/
├─ AGENTS.md
├─ Makefile                      # setup, dev-api, dev-web, db-up, db-migrate, lint, test, openapi, schema, gen-api
├─ docker-compose.yml            # postgres (pgvector image), optional api/web
├─ .env.example
├─ .github/                      # workflows, CODEOWNERS, issue + PR templates
├─ docs/
│  ├─ MASTER_CONTEXT.md          # this file
│  ├─ rulebook/                  # Listening Rule Book (L-03): structure.md, generation.md, grading.md
│  ├─ api/openapi.json           # generated, committed
│  ├─ schemas/                   # generated JSON Schema, committed
│  ├─ decisions/                 # short ADRs (0001-tts-asr.md ...)
│  └─ reports/ wireframes/ review/ beta/
├─ libs/core/listening_core/     # SHARED python package (no web framework imports)
│  ├─ schemas/                   # question_bank.py answers.py grading.py transcript.py feedback.py
│  ├─ db/                        # base.py session.py models/ (SQLAlchemy models, all tables)
│  ├─ grading/                   # normalize.py numbers.py uk_us.json graders.py  (pure functions)
│  ├─ llm/                       # client.py structured.py cache.py
│  └─ config.py                  # settings from env
├─ apps/
│  ├─ api/                       # FastAPI service
│  │  ├─ app/{main.py,routers/,schemas/,services/,deps.py}
│  │  ├─ alembic/                # migrations
│  │  └─ tests/
│  ├─ pipeline/                  # offline content factory (LangGraph)
│  │  ├─ graphs/ nodes/ prompts/ tts/ asr/ evals/ seed/ cli.py
│  │  └─ tests/
│  ├─ review/                    # Streamlit review tool
│  └─ web/                       # Next.js
│     ├─ src/app/                # routes
│     ├─ src/components/{player,questions,session,results,feedback,progress}/
│     ├─ src/lib/api/            # generated client (do not edit by hand)
│     └─ e2e/                    # Playwright
```

Dependency rule: `apps/*` may import `libs/core`. `libs/core` never imports from `apps/*`. `apps/api` and `apps/pipeline` never import each other.

---

## §3 System overview

```
OFFLINE (content factory, apps/pipeline, LangGraph)
 Rule Book ──┐
             ▼
 plan_section → write_script → check_script → synthesize_audio → transcribe_align → store_transcript
                                                                                        │
                    ┌──────────── retry (max 2, with validator feedback) ◄──────────┐   ▼
                    │                                                                │ generate_questions
 save_to_bank ◄─ pass ◄─ validate_solver ◄─ verify_evidence ◄─ extract_keys_evidence ◄┘
      │ (status=validated)
      ▼
 Review tool (human) → approved → Test published (4 sections, 40 questions)

ONLINE (learner, apps/api + apps/web)
 Next.js ──► FastAPI ──► PostgreSQL
   start attempt (exam|practice) → audio via signed URL (exam: once) → autosave answers
   submit → GRADE (pure code, libs/core/grading) → SCORE (raw, band estimate, section/type)
         → background: error tagging → LLM explanations (cached) → progress update
   results page → feedback page (transcript + evidence) → progress dashboard → recommendations
```

---

## §4 IELTS Listening domain rules

(These are product rules for our platform. The Rule Book in `docs/rulebook/` expands them. Original wording only: never copy text from Cambridge or official IELTS materials.)

**Test structure**: 4 sections, 10 questions each, 40 total, 1 mark per question.
- Section 1: conversation between two people, everyday social context.
- Section 2: monologue, everyday social context.
- Section 3: conversation between up to four people, educational or training context.
- Section 4: monologue on an academic subject.

**Question types** (`QuestionType` enum, exact strings):
`form_completion`, `note_completion`, `table_completion`, `flow_chart_completion`, `summary_completion`, `sentence_completion`, `short_answer`, `mcq_single`, `mcq_multi`, `matching`, `map_labelling`, `plan_labelling`, `diagram_labelling`.

Families: *text-answer* = the seven completion/short-answer types; *choice-answer* = `mcq_single`, `mcq_multi`, `matching`, and the three labelling types.

**Default blueprint** (configurable in `apps/pipeline/seed/blueprint.yaml`, a product default and not an official claim):
- S1: form/note/table completion, sentence completion
- S2: mcq_single, matching, map or plan labelling
- S3: mcq_single, mcq_multi, matching, sentence completion
- S4: note/summary completion, short answer, flow chart completion

**Modes**
- *Exam*: each section's audio plays once. No pause, seek or replay. Section order is fixed and the learner cannot return to an earlier section's audio. After the last audio ends, a configurable review window (`EXAM_REVIEW_SECONDS`, default 120) allows answer edits. Server enforces all of this (§7, L-23).
- *Practice*: pause, replay, speed 0.75/1/1.25, single-section attempts allowed, transcript available only after submit.
- *After submit* (both modes): answers are locked. For review (feedback page) the learner can replay the audio of the attempt's sections without limit (these plays are not counted) and read each section's full transcript.

**Marking**: 1 mark per correct answer. No negative marking. No partial marks. Blank = 0. Spelling must be correct. Word limit exceeded = 0. Details in §8.

**Band estimate**: raw score out of 40 mapped by the table in §8. Shown only for a full 40-question attempt, always labelled **Estimated**. Our tests are not calibrated against official tests, so the band is an estimate.

---

## §5 Data model (PostgreSQL)

All PKs are UUID (`gen_random_uuid()`), all tables have `created_at`, mutable ones `updated_at`. JSONB where noted. Models live in `libs/core/listening_core/db/models/`.

| Table | Key columns |
|---|---|
| `users` | id, email (unique), password_hash, display_name, role (`learner`/`admin`) |
| `audios` | id, storage_key, duration_s, source (`tts`/`real`), speakers (JSONB), loudness_lufs, qa_status (`pending`/`pass`/`fail`), qa_report (JSONB) |
| `transcripts` | id, audio_id (FK, unique), segments (JSONB: `[{start_s,end_s,speaker,text,words:[{w,start_s,end_s}]}]`), source (`script_aligned`/`asr`) |
| `tests` | id, title, status (`draft`/`published`), blueprint (JSONB) |
| `sections` | id, test_id, section_no (1..4, unique per test), audio_id, instructions |
| `question_groups` | id, section_id, position, type (enum §4), instructions, word_limit (JSONB), options (JSONB), n_correct, allow_reuse, image_key, template (text) |
| `questions` | id, group_id, number (1..40, unique per test), prompt (JSONB), correct_answer (JSONB), accepted_answers (JSONB list), evidence (JSONB `{start_s,end_s,quote}`), distractor_note, difficulty (1..5), status (`draft`/`validated`/`approved`/`rejected`), validation (JSONB), prompt_versions (JSONB), reject_reason |
| `generation_runs` | id, section_no, topic, state (JSONB), status, retries, cost_usd, test_id nullable |
| `attempts` | id, user_id, test_id, mode (`exam`/`practice`), section_nos (int[]; all four for full), status (`in_progress`/`submitted`), started_at, submitted_at, raw_score, band_estimate (numeric nullable), section_scores (JSONB), current_section |
| `attempt_sections` | attempt_id, section_no, started_at, deadline_at, audio_play_count, last_audio_url_issued_at |
| `answers` | id, attempt_id, question_id, response (JSONB), saved_at, is_correct, reason_code, error_tags (text[]); unique (attempt_id, question_id) |
| `feedback` | id, answer_id, explanation (JSONB), lang (`en`/`bn`, the requested language), model, prompt_version, status (`pending`/`ready`/`failed`); unique (answer_id, lang) |
| `user_type_stats` | user_id, question_type, attempted, correct (unique user+type) |
| `user_error_stats` | user_id, error_tag, count (unique user+tag) |
| `progress_processed_attempts` | attempt_id (PK) (makes progress updates idempotent) |
| `llm_cache` | key (PK, hash), response (JSONB), model, created_at, expires_at |
| `llm_daily_spend` | day (UTC date, PK), usd (reserved and settled spend), created_at, updated_at |

Rules: never edit an applied Alembic migration, add a new one. One migration per PR. Questions are immutable once their test is `published` (create a new version instead).

---

## §6 Shared schemas (single source of truth)

Defined in `libs/core/listening_core/schemas/` with Pydantic v2. Everything below is normative.

```python
class QuestionType(StrEnum): ...   # the 13 strings in §4

class Evidence(BaseModel):
    start_s: float; end_s: float; quote: str      # quote must appear in the transcript, verified by code

class WordLimit(BaseModel):
    max_words: int                                # e.g. 2 for "NO MORE THAN TWO WORDS"
    allow_number: bool = False                    # "AND/OR A NUMBER"

class Option(BaseModel):
    key: str                                      # "A", "B", ...
    text: str

class Question(BaseModel):
    id: UUID
    number: int | None                            # 1..40, assigned at test assembly
    type: QuestionType
    prompt: dict                                  # text types: {"label": "Name of the hotel"} ;
                                                  # mcq: {"stem": "..."} (options live on the group) ;
                                                  # matching/labelling: {"item": "..."}
    correct_answer: str | list[str]               # text: the canonical string ; choice: option key
    accepted_answers: list[str] = []              # text types only; includes correct_answer; all valid surface forms
    evidence: Evidence
    distractor_note: str | None = None
    difficulty: int = 3                           # 1..5
    status: Literal["draft","validated","approved","rejected"] = "draft"

class QuestionGroup(BaseModel):
    id: UUID; type: QuestionType; instructions: str
    word_limit: WordLimit | None                  # required for text-answer types
    options: list[Option] | None                  # required for choice-answer types
    n_correct: int | None                         # mcq_multi: how many options are correct (>=2)
    allow_reuse: bool = False                     # matching: may an option be used twice
    image_key: str | None                         # map/plan/diagram labelling
    template: str | None                          # form/note/table/flow_chart/summary: markdown with {{Q:<question_id>}} placeholders
    questions: list[Question]
```

**Answer payloads** (what the learner sends):
- text-answer types: `{"text": "Greenwood"}` (max 200 chars)
- choice-answer types: `{"choice": "C"}`
- `mcq_multi`: one answer per question slot in the group; the UI distributes the selected letters into the group's question slots in sorted order; grading treats the group's slots as a set (order irrelevant, each distinct correct letter = 1 mark).
- Clearing: an empty value clears an answer: `{"text": ""}` or `{"choice": ""}`. The API stores it, the UI counts the question as unanswered, and grading gives `blank`. There is no other way to remove a saved answer.

**Public vs private**: `QuestionPublic` (served before submit) contains only `id, number, type, prompt, group instructions/options/word_limit/template/image`. It must **not** contain `correct_answer`, `accepted_answers`, `evidence`, `distractor_note`, `difficulty`.

**Grading result**
```python
class ReasonCode(StrEnum):
    correct; blank; wrong; spelling_near_miss; plural_mismatch; exceeds_word_limit; invalid_option
class GradeResult(BaseModel):
    question_id: UUID; is_correct: bool; reason_code: ReasonCode; matched_answer: str | None
```

**Transcript**: `Transcript{audio_id, source, segments:[Segment{start_s,end_s,speaker,text,words:[Word{w,start_s,end_s}]}]}`.

**Explanation** (LLM output): `Explanation{why_wrong:str, where_in_audio:str, tip:str, error_tag:ErrorTag}` with `ErrorTag` one of `spelling, plural, word_limit, number_confusion, blank, distractor_trap, paraphrase_miss, missed_signpost, other`.

---

## §7 API (FastAPI, prefix `/api/v1`, JSON)

Errors always use `{"error":{"code":"snake_case_code","message":"human text"}}` with proper HTTP status. Auth: `Authorization: Bearer <JWT>`; admin endpoints use `X-Admin-Key` or an admin user.

| Method + path | Purpose |
|---|---|
| `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh`, `GET /auth/me` | accounts (L-21). Login returns `Token` and sets the `refresh_token` cookie; refresh reads that cookie and returns a new `Token` (401 `not_authenticated` if missing, expired or invalid) |
| `GET /tests`, `GET /tests/{id}` | catalog of **published** tests |
| `POST /attempts` `{test_id, mode, section_nos?}` | start, or return the existing in-progress attempt for same user+test+mode |
| `GET /attempts/{id}` | `AttemptState`: sections, `QuestionPublic` groups, saved answers, deadlines, status |
| `POST /attempts/{id}/sections/{n}/start` | marks the section started, sets deadline |
| `GET /attempts/{id}/sections/{n}/audio` | returns `{url, expires_at}` signed URL. Exam: once per section else `403 audio_already_played`. After submit (both modes): any section of the attempt, unlimited, for review |
| `GET /attempts/{id}/sections/{n}/transcript` | `SectionTranscript{section_no, segments:[{start_s,end_s,speaker,text}]}`: the section's full transcript. Owner only, only after submit (`409 attempt_not_submitted`), only the attempt's sections (`409 section_not_started`); `404 not_found` if the section has no readable transcript |
| `GET /audio/files/{key}?expires&sig` | local-store audio via HMAC-signed URL (no bearer auth; `403` on bad or expired signature; supports `Range`) |
| `PUT /attempts/{id}/answers/{question_id}` `{response}` | idempotent upsert |
| `PUT /attempts/{id}/answers` `{answers:[...]}` | batch autosave (max 40) |
| `POST /attempts/{id}/submit` | lock, grade, score, enqueue feedback |
| `GET /attempts/{id}/result` | raw, accuracy_percent (0–100), band estimate, section/type scores, per-question graded rows with correct answer + evidence (only after submit) |
| `GET /attempts/{id}/feedback?lang=en|bn` | explanations of wrong and blank answers in `lang` (default `FEEDBACK_DEFAULT_LANG`); `status: pending|ready` for polling. When `ready`, every item has an explanation: the LLM's, or the deterministic fallback text (§11). The first request in a language starts its explanations |
| `GET /me/progress`, `GET /me/recommendations` | progress + next practice: up to 3 `Recommendation{test_id, section_no, question_type, question_types, reason, tip}`, one practice set (single section) each; `reason` is `weakest_type` or `least_practiced` |
| `GET /admin/questions?status&test_id`, `GET/PATCH /admin/questions/{id}`, `POST /admin/questions/{id}/approve|reject` `{reason}`, `POST /admin/tests/{id}/publish`, `POST /admin/audio` (raw MP3 body, returns `{id, storage_key}` of the new `audios` row) | review tool + uploads; a test publishes only when all 40 questions are approved |
| `GET /health`, `GET /ready` | ops |

`docs/api/openapi.json` is generated (`make openapi`) and committed. CI fails if it is stale. The web client is generated from it (`make gen-api`).

---

## §8 Grading and scoring specification

Code: `libs/core/listening_core/grading/`. Pure functions, no I/O, no LLM.

**normalize(s)**: Unicode NFKC, trim, collapse whitespace to single spaces, casefold, strip leading/trailing `. , ; : ! ?`. Keep inner hyphens and apostrophes. No stemming. No fuzzy matching for marks.

**grade_text_answer(question, group, response)** in order:
1. empty after normalize → `blank`.
2. count words (split on whitespace; hyphenated compound = 1 word; each digit-number = 1 word). If `> max_words` (number allowance applies only if `allow_number`) → `exceeds_word_limit`, 0.
3. Build the accepted set: normalize every item in `accepted_answers`, plus automatic expansions: integer numerals 0..100 <-> words (`20` <-> `twenty`) and UK/US spelling pairs from `uk_us.json`.
4. normalized response in accepted set → `correct`, 1 mark.
5. else if it equals an accepted answer with a plural/singular difference (`s`/`es`) → `plural_mismatch`, 0.
6. else if edit distance (Damerau-Levenshtein) <= 1 for length >= 5, or <= 2 for length >= 9 → `spelling_near_miss`, **0 marks** (used only for feedback tags).
7. else `wrong`.

**grade_choice_answer**: missing or empty → `blank`; normalize key to uppercase; not in group options → `invalid_option`; equals correct → `correct`. `matching` with `allow_reuse=False`: a repeated key across questions of the group is allowed to be submitted but only the first (lowest number) matching question earns a mark if it is correct. `mcq_multi`: group-level set logic as in §6.

**Scoring** (`apps/api/app/services/scoring.py`): raw = sum of marks. Section score = marks per section. Per-type accuracy. Band from this table (config file `band_table.json`):

| Raw (of 40) | Band |
|---|---|
| 39-40 | 9 |
| 37-38 | 8.5 |
| 35-36 | 8 |
| 32-34 | 7.5 |
| 30-31 | 7 |
| 26-29 | 6.5 |
| 23-25 | 6 |
| 18-22 | 5.5 |
| 16-17 | 5 |
| 13-15 | 4.5 |
| 11-12 | 4 |
| 0-10 | `null` with label "Below Band 4 (no estimate)" |

Band is computed only when the attempt includes all 4 sections (40 questions). Partial attempts show raw score and accuracy percent only.

---

## §9 Content pipeline (LangGraph, `apps/pipeline`)

State (`GenerationState`, Pydantic): `section_no, topic, accent_profile, blueprint_slice, script, audio_id, audio, transcript, needs_transcript_review, groups, validation, retry_count, status, cost_usd`. `audio` is the TTS result without file paths: `duration_s, sample_rate, speakers, turns:[{index, speaker_id, text, start_s, end_s}]`.

Nodes (file in `apps/pipeline/nodes/`, owner in brackets):
1. `plan_section` [C]: choose topic, speakers, question types from blueprint + Rule Book.
2. `write_script` [C, L-13]: LLM writes the script, plants "answer-bearing facts" with natural distractors.
3. `check_script` [C]: word count (about 150 words/min x target duration, +-10%), speaker count by section type, no stage directions or markup.
4. `synthesize_audio` [C, L-08]: TTS, one voice per speaker. Stores the MP3 through the AudioStore, creates its `audios` row (`source` `tts`, `qa_status` `pending`) and sets `audio_id` and `audio`.
5. `transcribe_align` [C, L-08/L-11; word level = stretch L-09]: builds a `script_aligned` transcript from the per-turn timings returned by TTS (turn-level timestamps, `words` empty). With `ASR_PROVIDER` set, the audio is also transcribed and every script word gets its ASR time (L-09); coverage below 95% is a warning. Audio without a script (a real recording) is only transcribed (`asr`) and sets `needs_transcript_review`.
6. `store_transcript` [C, L-11]: persist transcript.
7. `generate_questions` [B, L-14]: structured output `QuestionGroup`s from the **full section transcript** and Rule Book generation rules.
8. `extract_keys_evidence` [B, L-15]: for each question: `correct_answer`, `accepted_answers`, exact `quote`, timestamps (via `find_quote`), `distractor_note`, `difficulty`.
9. `verify_evidence` [B, L-15, pure code]: quote must be found in the transcript (normalized fuzzy match >= 90). Else re-ask once, then flag.
10. `validate_solver` [B, L-16]: a different prompt (preferably a different model) answers the questions **without** keys; answers are compared using the real grader. Reject on: mismatch, evidence not found, ambiguity flag, `correct_answer` violating word limit, question text copying 8+ consecutive words from the transcript.
11. `save_to_bank` [C, L-17]: questions saved with status `validated`.

Edges: `validate_solver` fail and `retry_count < 2` -> back to `generate_questions` with the validator's feedback in the prompt. Fail after retries -> `needs_human`. Checkpointer: PostgreSQL (`langgraph-checkpoint-postgres`) so a run can resume.
Assembly: `listening-gen assemble` combines four validated sections into one `tests` row, numbers questions 1..40, status `draft`. A test becomes `published` only when all 40 questions are `approved`.

Audio source rule: default is TTS (script is known, transcript is exact). Real recordings (later) go through ASR (stretch task L-09) and need human transcript review. Without word timings, evidence timestamps are turn-level (start/end of the turn that contains the quote).

---

## §10 LLM layer rules

With LLM_DAILY_BUDGET_USD configured, API and offline workers reserve estimated cost in a shared UTC-day row before each provider attempt. Successful calls settle to reported usage. A failed settlement retains the reservation and returns the paid response. Offline jobs receive BudgetExceededError when funds run out. Learner-facing callers catch LearnerFallbackError on exhaustion, transient provider failure or invalid structured output after the repair retry, then use the deterministic §11 template.


- One wrapper `listening_core.llm.client.LLMClient` (`generate_structured(model_cls, system, user, *, model, temperature, max_tokens)`), built in L-50; cache, budget and rate limits are added on top in L-33. Providers are swappable by env. No direct provider SDK calls elsewhere.
- Every call returns a validated Pydantic object. On validation failure: one automatic repair retry, then raise.
- Prompts are files: `apps/pipeline/prompts/<name>.v<N>.md` and `apps/api/app/services/feedback/prompts/<name>.v<N>.md`. Prompts have a header with `name`, `version`, `inputs`. Saved outputs record `prompt_version`.
- Pass the **full** section transcript. We do not use RAG for the core flow: inputs are small and structured. No vector DB and no Graph RAG in v1. `pgvector` may be added later for duplicate-topic detection and for future modules.
- Never put the learner's raw free text into a system prompt. Treat transcript and learner text as data, not instructions.
- Tracing via Langfuse (or LangSmith) when `LANGFUSE_*` env vars exist. Log token counts and cost.
- Temperature: scripts 0.8, questions 0.4, validator 0.0, explainer 0.3.
- Tests use `FakeLLMClient` that returns canned objects. CI never calls a real LLM unless a job is explicitly marked `llm-live` and manual.

---

## §11 Feedback, tagging, progress, recommendations

Flow after `POST /submit`: grade (sync) -> score -> response returns -> background job: (1) tag errors, (2) explain wrong/blank answers, (3) update progress.
- Error tagging: rule-based first (`spelling_near_miss` -> `spelling`, `plural_mismatch` -> `plural`, `exceeds_word_limit` -> `word_limit`, `blank` -> `blank`, digit pairs like 13/30 or 15/50 -> `number_confusion`). LLM only for the rest, returning one of `distractor_trap`, `paraphrase_miss`, `missed_signpost`, `other`, with a confidence.
- Explanation input: question, learner answer, correct answer, evidence quote, +-20 s transcript window, relevant Rule Book snippet. Output `Explanation` (§6). Check in code that the explanation does not state a different correct answer. Cache by `(question_id, normalized_response, prompt_version, lang)`.
- Language: `lang` param, default `en` (`FEEDBACK_DEFAULT_LANG`); `bn` allowed (Bangla text with English technical terms). Submit explains the default language; another language is explained when it is first requested. Each (answer, language) is explained once.
- Fallback if the LLM fails: deterministic template (correct answer + evidence quote + tag), stored as `ready`. If an answer's stored data cannot be read, a fixed "explanation unavailable" text is stored as `failed`. Both templates are English only for now, also for a `bn` request. Learners always get text.
- Progress: update `user_type_stats` and `user_error_stats` once per attempt (idempotent via `progress_processed_attempts`).
- Recommendation: weakest question type by accuracy (min 10 attempted answers, else the least-seen type) plus top error tags, choose an unseen approved practice set. LLM writes only a 2-sentence tip from structured stats.
  A practice set is one section of a published test that no attempt of the learner includes. The type is chosen among the types of those sets; up to 3 sets of it, newest test first; ties follow the `QuestionType` order. The tip input is the type, the accuracy rounded to 10 % and the type's top error tag; if the LLM fails, a fixed tip per error tag.

---

## §12 Frontend architecture (`apps/web`)

- Next.js App Router, TypeScript `strict`, Tailwind, TanStack Query. API calls only through the generated client in `src/lib/api`. Never hand-write request/response types.
- Browser talks to Next route handlers (`/api/proxy/*`) that forward to FastAPI and hold the JWT in an httpOnly cookie.
- Question rendering: `src/components/questions/registry.ts` maps `QuestionType` -> renderer. A renderer draws one whole question group, and the session page mounts it once per group (never once per question). It receives `{group, answers, onChange, disabled}`: `answers` maps question id -> the current `TextAnswer` or `ChoiceAnswer` (a missing id means unanswered), and `onChange(questionId, answer)` emits one answer for one question slot (§6), once per slot that changes. To clear a slot a renderer emits the empty answer (`{"text": ""}` or `{"choice": ""}`), never `undefined` or `null`. A template group draws its template once, with an input at every placeholder. `mcq_multi` fills its slots as §6 describes. `matching` and the labelling types show the option list once above their items. Adding a type = adding one renderer + one registry line.
- Session page keeps answers in a local store, autosaves with 500 ms debounce through the batch endpoint, shows save status, retries with backoff, and restores from the server on reload.
- The server is the authority for deadlines and audio rules. The UI only reflects them.
- Accessibility: keyboard operable, labelled inputs, visible focus, contrast AA, `prefers-reduced-motion`.
- Until the backend exists, develop against MSW mocks built from `docs/api/openapi.json` examples and fixtures in `libs/core/tests/fixtures/`.

---

## §13 Security, privacy, configuration

Set `CORS_ORIGINS` to the comma-separated web origins. Set `TRUSTED_PROXIES` to explicit ingress IPs or CIDRs. Only those peers may forward the client IP and HTTPS scheme for auth throttling and HSTS. Configure the ingress to overwrite untrusted forwarding headers, and use Uvicorn with `--no-proxy-headers` so the application sees the original peer. Empty settings trust no proxy and permit no cross-origin credentials.


- Pre-submit endpoints must never expose `correct_answer`, `accepted_answers`, `evidence`, `distractor_note` (automated leak test in L-46).
- Audio only via short-lived signed URLs (TTL 15 min, HMAC with `AUDIO_URL_SECRET` or S3 presign). No public bucket.
- Passwords hashed with argon2. Access JWT expiry 60 min. Refresh token: stateless JWT signed with `JWT_SECRET`, expiry 7 days, sent only as the httpOnly `refresh_token` cookie, with a token-type claim so it is never accepted as an access token. No server-side token store (no table, no migration). Rate limit auth and submit.
- Users access only their own attempts (403 otherwise).
- Secrets only from env. `.env.example` lists names, never values. Never commit keys.
- Env vars: `DATABASE_URL, JWT_SECRET, ADMIN_API_KEY, AUDIO_STORE (local|s3), S3_ENDPOINT, S3_BUCKET, S3_ACCESS_KEY, S3_SECRET_KEY, AUDIO_URL_SECRET, LLM_PROVIDER, LLM_API_KEY, LLM_MODEL_GENERATOR, LLM_MODEL_VALIDATOR, LLM_MODEL_EXPLAINER, LLM_DAILY_BUDGET_USD, TTS_PROVIDER, TTS_API_KEY, ASR_PROVIDER, ASR_API_KEY, LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, LANGFUSE_HOST, EXAM_REVIEW_SECONDS, FEEDBACK_DEFAULT_LANG`.

---

## §14 Quality and testing

- Python: `ruff check`, `ruff format --check`, `mypy`, `pytest`. Web: `eslint`, `tsc --noEmit`, `vitest`. E2E: Playwright.
- Every PR adds or updates tests for what it changes. Grading changes must extend the golden suite (`libs/core/tests/golden/grading_cases.yaml`).
- Database tests run against a real PostgreSQL service (compose locally, service container in CI).
- LLM quality is measured by `apps/pipeline/evals` (L-44), not by eyeballing.
- Test naming: `test_<unit>_<behavior>`. Fixtures shared via `libs/core/tests/fixtures/`.

---

## §15 Collaboration rules

**Roles** (letters match the WBS sheet): A Backend lead, B AI/LLM, C Audio and content pipeline, D Frontend, E Full-stack and QA.

**Ownership** (CODEOWNERS; replace `@A`..`@E` with real usernames):
```
/libs/core/listening_core/schemas/        @B @A
/libs/core/listening_core/db/             @A
/libs/core/listening_core/grading/        @E
/libs/core/listening_core/llm/            @B @A
/apps/api/                                @A
/apps/api/app/services/feedback/          @B
/apps/pipeline/prompts/                   @B
/apps/pipeline/                           @C
/apps/review/                             @C
/apps/web/                                @D
/apps/web/src/components/questions/       @D @E
/docs/rulebook/                           @B @E
/docs/MASTER_CONTEXT.md                   @A @B
/.github/ /Makefile /docker-compose.yml   @A
```

**Contracts** are: `libs/core/.../schemas/*`, `docs/api/openapi.json`, DB migrations, `docs/MASTER_CONTEXT.md`, Rule Book. Changing one needs: label `contract-change`, a PR note on who is affected, review by the contract's owner. Do not change a contract silently inside a feature PR.

**Branching and PRs**
- Branch `feat/L-22-session-api` (task id + slug). One task = one PR = one issue.
- PR title `[L-22] Test catalog and session API`. Description ends with `Closes #<issue>`.
- Squash merge. At least one review from someone other than the author. CI must be green.
- PR description sections: *What / Why / How tested / Assumptions / Contract changes (yes/no)*.

**Definition of done**: acceptance criteria met, tests added and passing, lint/type checks pass, docs updated if behavior or contracts changed, no secrets, task issue checklist ticked, PR summary readable by a junior teammate.

**Parallel work**: when a dependency is not merged yet, code against the contract in this file and mark stubs `# TODO(L-xx): replace when L-xx merges`. Never copy a dependency's code into your branch.

---

## §16 Agent operating rules

1. Read `AGENTS.md`, this file, then your task prompt. Quote the section numbers you rely on in your plan.
2. Plan before coding: list files to create or change. They must stay inside the task's **scope**. Touching anything else needs an explicit note in the PR.
3. Never invent endpoints, fields, enum values or table columns. If §5, §6 or §7 lacks something you need, use the most conservative option, record it under *Assumptions*, and keep the change minimal.
4. No LLM calls inside grading, scoring or session logic (P1, P2).
5. No new dependencies unless the task requires them. Prefer the standard library and existing packages in §2.
6. Write tests first or alongside. Run `make lint test` and fix everything you broke.
7. No secrets, no real API calls in tests, no large binaries in git.
8. Keep diffs small and focused. No drive-by refactors.
9. Finish with a PR summary: what changed, how to verify in 3 commands, assumptions, follow-ups.
10. If you are unsure and cannot ask, stop at the safest working state and say what is blocked.

---

## §17 Task index

The task list with owners, days (one 3-day sprint: D1-D3, plus Stretch), dependencies and estimates is in the WBS sheet and in `listening_wbs_tasks.tsv`. Each task has `prompts/L-xx.md`.
