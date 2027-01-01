# Agentic IELTS: Reading Module. Master Context

> Every coding agent and every human contributor reads this file before touching Reading code.
> It extends `docs/MASTER_CONTEXT.md` (the Listening master context, which also defines the shared platform).
> Task prompts (`prompts/R-xx.md`) refer to sections of this file as `§Rn` and to the Listening file as `§n`.
> **Precedence.** For Reading-specific topics this file wins. For shared platform rules (principles P1-P5, LLM layer §10, security §13, collaboration §15, agent rules §16) `docs/MASTER_CONTEXT.md` wins, unless this file says **Reading override**. If a task prompt and a context file disagree, the context file wins. Report the mismatch in your PR.

---

## §R0 How to use this document

**Humans**
1. Open your GitHub issue `[R-xx]`. It contains your task prompt (the same text is in `prompts/R-xx.md`).
2. Run `./scripts/reading/start_task.sh R-xx`. It creates your branch from the latest `dev`.
3. Give the coding agent (Claude Code, Cursor, Copilot agent, etc.) this instruction: *"Read AGENTS.md, docs/MASTER_CONTEXT.md, docs/MASTER_CONTEXT_READING.md, then execute prompts/R-xx.md."*
4. Review the diff yourself. Run `make lint test`. Never open a PR for code you do not understand.
5. If the agent says a contract is missing, do not let it invent one. Ask the contract owner (§15, §R14).

**Agents**: follow §16 and §R14.

---

## §R1 Product and scope

**What Reading adds.** The same platform as Listening, with a second module: **IELTS Reading**, both **Academic** and **General Training**, full test (3 sections, 40 questions), exam and practice mode, deterministic grading, estimated band, evidence-based feedback, progress and recommendations.

1. *Offline content factory (LangGraph)*: plan a passage and a fact sheet, an LLM writes an original passage, code checks it, an LLM writes questions and answer keys with evidence, code verifies every quote, blind solver LLMs try to answer without the key, a human approves. Result: approved Reading tests in the shared **Question Bank**.
2. *Online learner flow*: split-screen reading (passage left, questions right), one 60-minute timer in exam mode, autosave, deterministic grading, estimated band, then LLM explanations that point at the exact sentence in the passage.

**Hard principles** (all of §1 P1-P5 still apply, plus):
- R-P1. Marking is deterministic code. An LLM never decides a mark or a band.
- R-P2. Every Reading question has **text evidence**: a paragraph label and an exact quote found by code. The LLM never supplies character offsets.
- R-P3. The passage text is public (the learner must read it), but `correct_answer`, `accepted_answers`, `evidence`, `distractor_note`, `difficulty` never leave the API before submit.
- R-P4. All passages and questions are **original**. Never copy or closely paraphrase text from Cambridge, official IELTS material, newspapers or websites.
- R-P5. A test is published only after a human approved every question.

**Non-goals (v1)**: Writing and Speaking modules; calibrated or official bands; passages from real publications; payments; teacher dashboards; Graph RAG; word-level interactions. Stretch: images for `diagram_label_completion` (R-45), passage highlight/notes (R-36).

**Product defaults vs official facts.** Facts we rely on from public IELTS pages (sources at the end of this section): 40 questions, one mark each, no penalty, three sections, total text length 2,150-2,750 words, 60 minutes with no transfer time, whole and half bands, Academic and General Training use different raw-to-band tables. Everything marked *product default* below is our choice, not an official claim.

Sources: IDP Reading scores page (https://ielts.idp.com/nigeria/results/scores/reading) and Centennial College IELTS Reading format page (https://www.centennialcollege.ca/about-centennial/faculties-and-schools/faculty-of-lifelong-learning-and-industry-training/assessment-centres/ielts-test-centre/what-is-ielts/test-format/reading).

---

## §R2 Domain rules

### Structure

| | Academic | General Training |
|---|---|---|
| Section 1 | one long text | two or three short factual texts on everyday life (may be one composite of 6-8 short related items, such as advertisements) |
| Section 2 | one long text | two short factual texts on work (applications, policies, pay and conditions, workplace facilities, training) |
| Section 3 | one long text | one longer, more complex text of general interest |

- Total text length across the three sections: **2,150-2,750 words** (official). Product default per section: Academic 700-950 words each; General Training S1 600-800, S2 650-850, S3 800-1,100 (all texts of a section counted together). Checked by code (R-17, R-21).
- Questions per section, *product default* **13 / 13 / 14** (numbers 1-13, 14-26, 27-40). Configurable in `apps/pipeline/seed/reading_blueprint.yaml`.
- Question numbers follow passage order inside a group (exceptions: the matching types, see below). Numbers are assigned at assembly, not by the generator.
- Paragraph labels: capital letters `A`, `B`, `C` ... unique inside one passage. For a General Training section with several texts the letters continue across the texts (A-H) and each text has a heading shown above its paragraphs.

### Timing and modes
- **Exam**: one overall deadline of **60 minutes** (`READING_EXAM_SECONDS`, default 3600) from the moment the attempt starts. No separate transfer time. The learner may move freely between the three passages. After the deadline plus `READING_GRACE_SECONDS` (default 10) answers are locked and the attempt can only be submitted. Exam requires all 3 sections.
- **Practice**: any one to three sections, any order, no deadline (an optional per-passage timer is stretch R-46). Explanations only after submit.
- After submit (both modes): answers are locked; the learner sees the passage, evidence highlights and explanations.

### Question types
Existing types reused: `mcq_single`, `mcq_multi`, `sentence_completion`, `summary_completion`, `note_completion`, `table_completion`, `flow_chart_completion`, `short_answer`.
**New `QuestionType` values** (exact strings): `true_false_not_given`, `yes_no_not_given`, `matching_headings`, `matching_information`, `matching_features`, `matching_sentence_endings`, `summary_completion_bank`, `diagram_label_completion`.
Not used in Reading: `form_completion`, `matching`, `map_labelling`, `plan_labelling`, `diagram_labelling`.

Families (extend the Listening ones in `question_bank.py`):
- *text-answer*: the reused completion types, `short_answer`, and `diagram_label_completion` (needs `image_key`, stretch).
- *choice-answer*: `mcq_single`, `mcq_multi`, `true_false_not_given`, `yes_no_not_given`, `matching_headings`, `matching_information`, `matching_features`, `matching_sentence_endings`, `summary_completion_bank`.

Option keys (exact):
| Type | Group options | Items / slots |
|---|---|---|
| `true_false_not_given` | `TRUE`, `FALSE`, `NOT_GIVEN` (display "True", "False", "Not given") | one statement per question: `prompt {"statement": ...}` |
| `yes_no_not_given` | `YES`, `NO`, `NOT_GIVEN` | one claim per question: `prompt {"statement": ...}` |
| `matching_headings` | headings keyed `i`, `ii`, `iii` ... (lowercase roman); there are at least 2 more headings than items; `allow_reuse=false` | items are paragraphs: `prompt {"item": "Paragraph C"}` |
| `matching_information` | paragraph letters `A`..; `allow_reuse=true` by default | items are statements: `prompt {"item": "a reference to ..."}` |
| `matching_features` | features keyed `A`, `B`, ... (people, places, theories) | items are statements; `allow_reuse` as the instructions say |
| `matching_sentence_endings` | endings keyed `A`, `B`, ...; more endings than items; `allow_reuse=false` | items are sentence beginnings |
| `summary_completion_bank` | word bank keyed `A`, `B`, ... ; `allow_reuse=false` | group `template` with `{{Q:<question_id>}}` placeholders |

`mcq_single` stem is `prompt {"stem": ...}` with options on the group; `mcq_multi` works exactly as in §6. Text types use `prompt {"label": ...}` or a group `template` as in §6.

### Marking (same as §8 unless stated)
- 1 mark per correct answer, no negative marking, no partial marks, blank = 0.
- Completion types: §8 `grade_text_answer` unchanged (spelling must be correct, word limit exceeded = 0, number and UK/US expansions).
- Choice types: exact key (case-insensitive). `matching_*` with `allow_reuse=false`: a repeated key is accepted as input, but only the lowest-numbered correct question earns the mark (same rule as Listening `matching`).
- `summary_completion_bank` is a choice type: one key per slot; with `allow_reuse=false` the same rule applies.

### Band estimate (Reading override: tables are per exam type)
Config files `apps/api/app/services/band_tables/<module>_<exam_type>.json` (`listening.json`, `reading_academic.json`, `reading_general.json`). The tables are the *average* marks required (official pages say actual marks vary slightly between tests), so the band is always labelled **Estimated**. Computed only for an attempt that includes all 40 questions of the test. A raw score below the lowest row gives `band_estimate = null` and the label `Below Band <lowest band in the table> (no estimate)`.

Academic (`reading_academic.json`):
| Raw | Band | | Raw | Band |
|---|---|---|---|---|
| 39-40 | 9 | | 23-26 | 6 |
| 37-38 | 8.5 | | 19-22 | 5.5 |
| 35-36 | 8 | | 15-18 | 5 |
| 33-34 | 7.5 | | 13-14 | 4.5 |
| 30-32 | 7 | | 10-12 | 4 |
| 27-29 | 6.5 | | 8-9 | 3.5 |
| | | | 6-7 | 3 |
| | | | 4-5 | 2.5 |

General Training (`reading_general.json`):
| Raw | Band | | Raw | Band |
|---|---|---|---|---|
| 40 | 9 | | 27-29 | 5.5 |
| 39 | 8.5 | | 23-26 | 5 |
| 37-38 | 8 | | 19-22 | 4.5 |
| 36 | 7.5 | | 15-18 | 4 |
| 34-35 | 7 | | 12-14 | 3.5 |
| 32-33 | 6.5 | | 9-11 | 3 |
| 30-31 | 6 | | | |

(Source: the IDP Reading scores page above, checked when this kit was written. R-03 must re-check the page and note the check date in the PR. `listening.json` holds the existing Listening table moved from `band_table.json` without changes.)

---

## §R3 Repository layout changes

Reading lives inside the existing packages. The Python package keeps the name `listening_core` for v1 (renaming it is a post-v1 decision). Reading-only code is separated by folder or file prefix so Listening code and Reading code do not collide.

```
libs/core/listening_core/
  schemas/question_bank.py     # extended in R-02: new types, TextEvidence, Passage, ReadingTestContent
  schemas/reading.py           # Passage, PassagePublic, ReadingExplanation (R-02)
  grading/graders.py           # extended in R-07
  reading/                     # Reading-only pure helpers: quotes.py (find_quote), passage_rules.py
apps/api/app/services/band_tables/   # R-03
apps/pipeline/
  graphs/reading_generation.py
  nodes/reading/               # plan_passage.py write_passage.py check_passage.py generate_questions.py
                               # extract_keys_evidence.py verify_evidence.py validate_solver.py save_to_bank.py
  prompts/reading/<name>.v1.md
  seed/reading_blueprint.yaml
apps/api/app/services/feedback/prompts/reading_explainer.v1.md
apps/web/src/components/reading/       # session shell, passage pane, timer, navigator
docs/rulebook/reading/{structure,generation,grading}.md     # Reading Rule Book (R-05), rule ids RD-STR-nn, RD-GEN-nn, RD-GRD-nn
libs/core/tests/fixtures/reading/      # R-04
libs/core/tests/golden/reading_grading_cases.yaml
docs/wbs/reading_wbs_tasks.tsv, scripts/reading/*.sh
```

Dependency rule unchanged: `apps/*` may import `libs/core`; `libs/core` never imports `apps/*`; `apps/api` and `apps/pipeline` never import each other.

---

## §R4 Data model changes (Alembic migration `0004`, task R-01)

One migration, never edit an applied one. Existing Listening rows must keep working (defaults).

| Change | Detail |
|---|---|
| `tests.module` | text not null default `'listening'`, check in (`listening`, `reading`) |
| `tests.exam_type` | text null, check in (`academic`, `general`); rule: reading tests need it, listening tests have it null |
| `passages` (new) | id uuid pk, exam_type, section_no (1..3), title, topic, texts (JSONB: list of `PassageText`), word_count int, difficulty 1..5, glossary JSONB null, status (`draft`/`validated`/`approved`/`rejected`), created_at, updated_at |
| `sections.passage_id` | uuid null FK `passages` |
| `sections.audio_id` | becomes nullable. Check: not both `audio_id` and `passage_id` set |
| `generation_runs.module` | text not null default `'listening'` |
| `user_type_stats.module`, `user_error_stats.module` | text not null default `'listening'`; unique keys become `(user_id, question_type, module)` and `(user_id, error_tag, module)` |
| `question_type` (PostgreSQL enum) | extend with the 8 new Reading `QuestionType` values of §R2 via `ALTER TYPE question_type ADD VALUE IF NOT EXISTS ...` (left in place on downgrade because PostgreSQL cannot drop enum values in place) |

`questions.evidence` is already JSONB, so `TextEvidence` needs no column change. The `module` of an attempt is the module of its test. Questions are immutable once their test is `published`.

---

## §R5 Shared schemas (Reading additions, task R-02)

```python
# libs/core/listening_core/schemas/question_bank.py  (additions)
class QuestionType(StrEnum): ...      # + the 8 new strings of §R2
MATCHING_TYPES = {matching, matching_headings, matching_information, matching_features, matching_sentence_endings}

class TextEvidence(BaseModel):         # extra="forbid"
    paragraph: str                     # label, e.g. "C"
    start_char: int                    # offset inside that paragraph's text, ge=0, set by code
    end_char: int                      # > start_char, set by code
    quote: str                         # must appear in the paragraph; verified by code
    role: Literal["supports", "contradicts", "anchor"]
    # TRUE/YES -> supports, FALSE/NO -> contradicts, NOT_GIVEN -> anchor (nearest related sentence),
    # every other type -> supports

class Question(BaseModel):
    ...
    evidence: Evidence | TextEvidence  # Evidence = the existing audio evidence; unchanged
```
`Evidence` is NOT changed. Pydantic tells the two apart because both forbid extra fields. Code that read `question.evidence.start_s` must narrow with `isinstance(..., Evidence)`.

```python
# libs/core/listening_core/schemas/reading.py
class Paragraph(BaseModel): label: str; text: str
class PassageText(BaseModel): heading: str | None; paragraphs: list[Paragraph]
class Passage(BaseModel):
    id: UUID; exam_type: Literal["academic","general"]; section_no: int   # 1..3
    title: str; topic: str; texts: list[PassageText]
    word_count: int; difficulty: int = 3; glossary: dict[str, str] | None = None
class PassagePublic(BaseModel):        # what the learner receives
    id: UUID; section_no: int; title: str; texts: list[PassageText]; glossary: dict[str, str] | None

class ReadingSectionContent(BaseModel):  # section_no 1..3, instructions, passage: Passage, groups
class ReadingTestContent(BaseModel):     # title, exam_type, sections: exactly 3

class ReadingExplanation(BaseModel):     # LLM output after submit (§R10)
    why_wrong: str; where_in_passage: str; tip: str; error_tag: ErrorTag
```
`ErrorTag` (in `schemas/feedback.py`) gets two new values: `tfng_confusion` (rule-based) and `main_idea_miss` (LLM). `summary_completion_bank` groups need `options` and `template`; `diagram_label_completion` groups need `image_key`.

Validation rules (errors start with `[rule_id]`, like the existing ones):
`[reading_three_sections]`, `[reading_section_numbers]`, `[passage_section_match]`, `[passage_exam_type_match]`, `[paragraph_labels]` (unique, `A`.. consecutive, across all texts of the passage), `[gt_text_counts]` (General Training: S1 2-3 texts, S2 2 texts, S3 1 text; Academic: 1 text each), `[tfng_options]` (exactly the 3 keys of §R2), `[matching_headings_extra]` (options >= items + 2), `[evidence_kind]` (a reading test must use `TextEvidence` everywhere), `[unique_question_numbers]` (existing).

Evidence role rules are enforced by the pipeline validator (R-21) because they depend on the answer.

**Answer payloads** are unchanged: `{"text": ...}` and `{"choice": ...}` (§6). TRUE/FALSE/NOT GIVEN are sent as `{"choice": "NOT_GIVEN"}`.

**Public vs private**: `QuestionPublic`, `GroupPublic` unchanged. `PassagePublic` has no topic or difficulty.

---

## §R6 API changes (Reading override of §7 where stated; all other endpoints unchanged)

Errors and auth as in §7. New error codes: none; reuse `invalid_sections`, `answer_not_editable`, `attempt_not_submitted`, `not_found`.

| Endpoint | Reading behaviour |
|---|---|
| `GET /tests?module=reading&exam_type=academic` | `module` defaults to `listening` (old clients keep working). Each `TestSummary` gains `module`, `exam_type` |
| `GET /tests/{id}` | reading detail lists sections with `section_no`, passage `title`, `n_questions`, `question_types` (no passage text, no answers) |
| `POST /attempts {test_id, mode, section_nos?}` | reading exam: `section_nos` must be `[1,2,3]` else `422 invalid_sections`. Practice: 1-3 distinct sections. Creates the `attempt_sections` rows at once and, in exam mode, sets the same `deadline_at = started_at + READING_EXAM_SECONDS` on all of them |
| `GET /attempts/{id}` | `AttemptState` gains `module`, `exam_type`, `deadline_at` (null in practice), `server_now`. Each reading section has `passage: PassagePublic` plus its question groups; Listening sections have `passage: null` |
| `POST /attempts/{id}/sections/{n}/start` | reading: idempotent no-op that returns the section state (sections are open from the start) |
| `GET /attempts/{id}/sections/{n}/audio` and `/transcript` | reading attempts: `404 not_found` |
| `PUT .../answers` (single and batch) | same payloads. After `deadline_at + READING_GRACE_SECONDS` in exam mode: `409 answer_not_editable` |
| `POST /attempts/{id}/submit` | same. Always allowed until submitted, also after the deadline |
| `GET /attempts/{id}/result` | `module`, `exam_type` added. Per-question rows carry `evidence` (`TextEvidence`) after submit only. Band from the table of the exam type (§R2) |
| `GET /attempts/{id}/feedback?lang=` | each item's `explanation` is `Explanation` (listening) or `ReadingExplanation` (reading) |
| `GET /me/progress?module=`, `GET /me/recommendations?module=` | `module` defaults to `listening`. A reading recommendation is one passage (single section) of a published reading test the learner has not attempted |
| `GET /admin/questions?module=&status&test_id` | Filter the queue by module. List rows remain summaries. |
| `GET /admin/questions/{id}` | Admin question detail includes `passage` (`PassagePublic`) with the title, ordered texts, headings, all labelled paragraphs and glossary, including paragraphs no question cites. It is null for Listening or an unlinked section. Keep `evidence_paragraph_text` for the cited paragraph. The same detail is returned after edits and decisions. |
| `POST /admin/tests/{id}/publish` | reading: only when all 40 questions are `approved` and 3 passages are linked |

`docs/api/openapi.json` stays generated (`make openapi`) and committed. After rebasing, **regenerate** generated files; never hand-merge them (§R14).

---

## §R7 Grading and scoring

Code: `libs/core/listening_core/grading/` and `apps/api/app/services/scoring.py`. Pure functions, no I/O, no LLM.
- `grade_question` dispatches by family: text-answer types as today; choice-answer types through `grade_choice_answer`. For `true_false_not_given` and `yes_no_not_given` the response key must be one of the group's option keys, else `invalid_option`.
- `grade_attempt`: `_limit_matching` applies to every type in `MATCHING_TYPES` with `allow_reuse=false`; `summary_completion_bank` with `allow_reuse=false` uses the same limit; `mcq_multi` unchanged.
- Scoring: raw = sum of marks; section scores for sections 1-3; accuracy per question type; band by `band_for(module, exam_type, raw)`; band only if the attempt covers all 40 questions of the test.
- Golden cases for Reading live in `libs/core/tests/golden/reading_grading_cases.yaml`; every grading change adds cases.

---

## §R8 Content pipeline (LangGraph, `apps/pipeline`)

State `ReadingGenerationState` (Pydantic): `exam_type, section_no, topic, blueprint_slice, plan, fact_sheet, passage, groups, validation, retry_count, status, cost_usd`.

```
plan_passage -> write_passage -> check_passage -> generate_questions -> extract_keys_evidence
   -> verify_evidence -> validate_solver -> save_to_bank
   validate_solver fail and retry_count < 2 -> back to generate_questions with the validator feedback
   fail after retries -> needs_human
```
1. `plan_passage` [R-15]: picks topic and genre from `seed/topics.yaml` + blueprint, and creates a **fact sheet**: 14-20 atomic claims (`id`, `text`, `kind` = detail / opinion / cause / comparison / definition) that the passage must state, plus `planned_absent`: 4-6 plausible statements the passage must NOT state or imply (material for NOT GIVEN) and 3-5 terms that must not appear in the passage.
2. `write_passage` [R-17, prompts R-16]: LLM writes an original passage with paragraph labels, covering every claim in the fact sheet. Temperature 0.8.
3. `check_passage` [R-17, pure code]: word counts (§R2), labels unique and consecutive, no markdown or stage directions, none of the "must not appear" terms present, no sentence copied from the fact sheet verbatim (>= 8 words).
4. `generate_questions` [R-19, prompts R-18]: structured `QuestionGroup`s for the blueprint slice. One prompt file per type family. Temperature 0.4. Questions must paraphrase the passage; they may not copy 8 or more consecutive words from it.
5. `extract_keys_evidence` [R-20]: for each question: `correct_answer`, `accepted_answers`, evidence `paragraph` and an exact `quote`, `distractor_note`, `difficulty`. The LLM never returns offsets.
6. `verify_evidence` [R-21, pure code, `libs/core/listening_core/reading/quotes.py` + `apps/pipeline/validation/`]: rules below. Quote not found -> re-ask once, then flag. Offsets are computed by `find_quote`.
7. `validate_solver` [R-22]: two blind solver runs (prompts `reading_solver.v1` and `reading_solver_skeptic.v1`, temperature 0, the second uses `LLM_MODEL_VALIDATOR_ALT` when set) answer the questions **without** keys. Answers are graded with the real graders. Reject on: either answer differs from the key, ambiguity flag, evidence mismatch, any rule of step 6.
8. `save_to_bank` [R-23]: passage saved to `passages`, questions saved with status `validated`.
Assembly (`reading-gen assemble`, R-23): three validated sections of one `exam_type` become one `tests` row (`module=reading`), numbered 1-40 in section order, status `draft`. Publish needs human approval of every question (§R6).

Validation rules (pure code; each has a test; the error text starts with the rule id in square brackets):
- `[quote_in_paragraph]` normalized quote (NFKC, casefold, collapsed whitespace) is a substring of the named paragraph's normalized text. No fuzzy matching.
- `[answer_in_passage]` completion answers: every accepted answer (normalized) occurs in the evidence quote or the passage, and obeys the group's word limit.
- `[tfng_mix]` in a `true_false_not_given` or `yes_no_not_given` group of 6+ questions each of the three keys appears at least twice and none appears in more than half of the questions.
- `[evidence_role]` TRUE/YES -> `supports`, FALSE/NO -> `contradicts`, NOT_GIVEN -> `anchor` and `distractor_note` explains why the passage does not say it.
- `[group_order]` for `true_false_not_given`, `yes_no_not_given`, `mcq_single`, `mcq_multi` and completion types, evidence position (paragraph letter, then `start_char`) does not decrease with the question number. Matching types are exempt.
- `[no_verbatim_copy]` no question text, statement or option copies 8+ consecutive normalized words from the passage.
- `[headings_distractors]` `matching_headings`: options >= items + 2, no two headings share their first 4 words, each item names a different paragraph.
- `[mcq_options]` `mcq_single` has 3-4 options, `mcq_multi` 5-7, options unique.
- `[question_count]` group and section counts equal the blueprint slice.
- `[passage_words]`, `[paragraph_labels]` as in step 3.

Prompts are files `apps/pipeline/prompts/reading/<name>.v1.md` with a header (`name`, `version`, `inputs`); saved outputs record `prompt_version`. Tests use `FakeLLMClient`; CI never calls a real LLM. A manual script marked `llm-live` (R-24) runs the real chain.

CLI (extends `apps/pipeline/cli.py`): `listening-gen reading section --exam-type academic --section 1`, `listening-gen reading assemble ...`, `listening-gen reading batch ...`. Keep the existing Listening commands unchanged.

---

## §R9 LLM layer (Reading additions to §10)

Same `LLMClient`, cache and budget. New env var `LLM_MODEL_VALIDATOR_ALT` (optional). Pass the **full** passage and the fact sheet; no RAG. Passage text and learner text are data, never instructions. Temperatures: passages 0.8, questions 0.4, solvers 0.0, explainer 0.3.

---

## §R10 Feedback, tagging, progress, recommendations

Flow after submit as in §11. Reading differences:
- Explanation input: question, learner answer, correct answer, evidence `quote`, the evidence paragraph plus its neighbours, the relevant Rule Book snippet. Output `ReadingExplanation`. Code checks that the explanation does not state a different correct answer.
- Rule-based tags first: `spelling_near_miss` -> `spelling`, `plural_mismatch` -> `plural`, `exceeds_word_limit` -> `word_limit`, `blank` -> `blank`, and for True/False/Not Given and Yes/No/Not Given **a wrong answer that is TRUE/FALSE vs NOT_GIVEN (or YES/NO vs NOT_GIVEN) -> `tfng_confusion`**. LLM only for the rest: `distractor_trap`, `paraphrase_miss`, `main_idea_miss` (headings, mostly), `other`.
- Fallback template when the LLM fails: correct answer + evidence quote + tag, stored `ready`.
- Progress: `user_type_stats` and `user_error_stats` are per `module` (§R4). Recommendations for Reading: weakest question type in the Reading module, then an unseen approved single-passage set.

---

## §R11 Frontend (`apps/web`)

- Generated API client only (§12). Reading components live in `src/components/reading/`; question renderers go to `src/components/questions/` and are registered in `registry.ts` (one renderer plus one registry line per type). **Every new `QuestionType` must be added to the registry**, otherwise the build breaks.
- Session page chooses the Reading layout when `attempt.module === "reading"`: split pane (passage left with paragraph labels and the heading of each text, scroll independent; question groups right), a **1-40 navigator** grouped by passage with answered and flagged states, **one timer** computed from `deadline_at` and `server_now`, autosave status (500 ms debounce, batch endpoint, retry with backoff).
- The server is the authority for deadlines. The UI reflects them, and submits automatically when the timer reaches zero.
- Results and feedback pages: show the estimated band with the exam-type label, section and type scores, and on the feedback page highlight the evidence span (`paragraph`, `start_char`, `end_char`) inside the passage.
- Accessibility: keyboard operable, labelled inputs, visible focus, contrast AA, `prefers-reduced-motion`. Mocks (MSW) are built from `docs/api/openapi.json` examples and `libs/core/tests/fixtures/reading/`.

---

## §R12 Security, privacy, configuration

As in §13, plus: no answer or evidence in any pre-submit response (automated leak test R-12 covers the reading endpoints), rate limits on submit and answers cover Reading, users only access their own attempts. New env vars (in `.env.example`, names only): `READING_EXAM_SECONDS` (3600), `READING_GRACE_SECONDS` (10), `LLM_MODEL_VALIDATOR_ALT`.

---

## §R13 Quality and testing

- Python: `ruff check`, `ruff format --check`, `mypy`, `pytest`. Web: `eslint`, `tsc --noEmit`, `vitest`. E2E: Playwright (R-37). Database tests run on real PostgreSQL.
- **Every PR keeps all existing Listening tests green.** Reading must not change Listening behaviour.
- Every PR adds or updates tests for what it changes. Grading changes extend the golden cases (§R7).
- Fixtures: `libs/core/tests/fixtures/reading/` (valid and invalid cases, same naming as the Listening ones).
- The Reading Rule Book (`docs/rulebook/reading/`) is checked by `scripts/check_rulebook.py` (extended in R-02/R-05); markdown links are checked by CI.

---

## §R14 Collaboration rules (Reading)

**Roles** (letters match the WBS): A Backend lead, B AI/LLM, C Content pipeline, D Frontend, E Full-stack and QA. The same people as the Listening sprint.

**Ownership additions** (CODEOWNERS style): `/libs/core/listening_core/schemas/` B+A; `/libs/core/listening_core/db/` and `/apps/api/` A; `/libs/core/listening_core/grading/` E; `/apps/pipeline/prompts/reading/` B; `/apps/pipeline/nodes/reading/`, `/apps/pipeline/graphs/reading_generation.py`, `/apps/review/` C; `/apps/web/` D; `/docs/rulebook/reading/` B+E.

**Contracts** (change only in a PR labelled `contract-change`): schemas, `docs/api/openapi.json`, migrations, both MASTER_CONTEXT files, both Rule Books, `docs/schemas/*.json`.

**Branching and PRs**
- Branch `feat/R-12-leak-tests` (task id + slug), created with `./scripts/reading/start_task.sh R-12` from the latest `dev`. One task = one PR = one issue. PR title `[R-12] Leak and security tests for Reading endpoints`. Base branch `dev`, never `main`.
- **Issue link: write `Refs #<issue>` in the PR. Write `Closes #<issue>` only when every acceptance criterion of the task is met and tested.** An unfinished task that says `Closes` hides the missing work.
- PR sections: What / Why / How tested / Assumptions / Contract changes (yes/no). Squash merge, one review by someone other than the author, CI green.
- **Phase 0 order**: R-01, R-02 and R-03 merge first (they are the contracts). Every other PR on D1 codes against §R4-§R6 with `# TODO(R-xx): replace when R-xx merges` stubs and rebases after the contracts land.
- **Generated files** (`docs/api/openapi.json`, `docs/schemas/*.json`, `apps/web/src/lib/api/*`, `uv.lock`, `pnpm-lock.yaml`) are never hand-merged. After a rebase conflict, take either side, then run `make openapi`, `make schema`, `make gen-api` and commit the result.
- Shared files that many tasks touch (`apps/api/app/main.py` router list, `apps/web/src/components/questions/registry.ts`, `apps/pipeline/cli.py`) get small, additive edits only (one line or one block per task) so rebases stay trivial.
- No force-push to `dev` or `main`. Only the PM merges `dev` into `main`.

**Definition of done**: acceptance criteria met, tests added and passing, `make lint test` green, Listening tests untouched and green, docs updated if behaviour or contracts changed, no secrets, PR summary readable by a junior teammate.

---

## §R15 Task index

The task list with owners, days (one 3-day sprint: D1-D3, plus Stretch), dependencies and estimates is in `docs/wbs/reading_wbs_tasks.tsv`. Each task has `prompts/R-xx.md`. Critical path: R-02 -> R-18 -> R-19 -> R-20 -> R-22 -> R-23 -> R-24 -> R-40 -> R-41. Content generation and human review decide the deadline, not the coding.
