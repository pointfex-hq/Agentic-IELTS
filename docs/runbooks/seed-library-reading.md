# Generate a Reading seed test

Run these commands from the repository root with Python 3.12 and uv. Use a development database. Keep provider keys, learner data, draft questions and answer keys out of shared logs.

## Check the pipeline offline

Run `make setup` once. The focused smoke tests use `FakeLLMClient` and need neither a database nor a provider key.

```sh
uv run pytest -q apps/pipeline/tests/test_reading_pipeline_smoke.py
uv run listening-gen reading section --exam-type academic --section 1 --fake
uv run listening-gen reading section --exam-type general --section 2 --fake
```

The CLI examples exercise the section entry point. With no canned responses they can return a stub status. Unset `DATABASE_URL` for in-memory CLI checkpoints. The tests supply canned responses, exercise both three-section blueprints, check retry feedback and validate the assembled content against `ReadingTestContent`.

At the R-24 base revision, R-21 evidence verification, R-22 solver validation and R-23 bank writes and assembly are pending. The smoke suite checks quote offsets, grades canned answers and builds the draft in memory at these boundaries. It does not prove database persistence. The live runner refuses incomplete registries before spending money.

## Prepare a manual live run

1. Start PostgreSQL with `make db-up`. Export `DATABASE_URL` for the intended database and run `make db-migrate`.
2. Load `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL_GENERATOR` and `LLM_MODEL_VALIDATOR` from your private environment. Optionally set `LLM_MODEL_VALIDATOR_ALT` for the second solver.
3. Set a finite positive `LLM_DAILY_BUDGET_USD` within the approved daily allowance. Check that the models have entries in `LLM_PRICES` in [config.py](../../libs/core/listening_core/config.py). The client reserves spend against the shared UTC day in PostgreSQL. An unpriced model or exhausted budget stops generation.
4. Check that the [registry](../../apps/pipeline/nodes/reading/__init__.py) contains all generation and validation nodes. Saving also requires `save_to_bank`. Resolve any missing nodes before proceeding.

## Preview one section

```sh
uv run python apps/pipeline/scripts/reading_live_run.py --help
uv run python apps/pipeline/scripts/reading_live_run.py --exam-type academic --section 1
```

This manual `llm-live` command refuses CI execution. The preview uses the configured provider and incurs charges. It pauses before the bank write. Budget accounting still writes to PostgreSQL. Adding `--save` starts a **new paid run** and persists the section only after the solver passes.

## Build one draft test

For an offline draft of just one exam type, run the corresponding test case.

```sh
uv run pytest -q 'apps/pipeline/tests/test_reading_pipeline_smoke.py::test_draft[academic]'
uv run pytest -q 'apps/pipeline/tests/test_reading_pipeline_smoke.py::test_draft[general]'
```

For a database draft, first check that R-23 has installed the assembly command. Stop if the help command fails. Choose one exam type for all three sections.

```sh
uv run listening-gen reading assemble --help
for section in 1 2 3; do
  uv run python apps/pipeline/scripts/reading_live_run.py --exam-type general --section "$section" --save || break
done
```

Record the three validated section IDs from the bank. Supply them in section order to `uv run listening-gen reading assemble` using the argument format shown by R-23's help. The current baseline has no assembly CLI or confirmed ID flag. Check for one Reading draft with 13, 13 and 14 questions numbered 1–40, and 2,150–2,750 passage words in total. Leave publication to human review.

## Interpret the output

- `plan` gives the topic, genre, target range and group allocation. Compare `word_count` with that range. See [§R2 and §R8](../MASTER_CONTEXT_READING.md).
- Read each `violation` and `feedback` line. Bracketed rule IDs identify the failed check. A missing count or a solver that did not run is not a pass.
- `solver` gives the verdict. `retries` counts question regeneration attempts. The writer's passage retry is separate.
- On `needs_human`, stop assembly. Inspect the flagged prompts, quotes and solver feedback privately. Send the rule IDs and run details to the content reviewer. Correct the underlying issue and generate a replacement section after review. Never promote rejected questions manually.
- Exit code 0 indicates a successful preview or save. Check `status` to distinguish them. A nonzero exit means the section must not be used for assembly.

## Cost log

Fake runs cost USD 0 in provider fees. Live cost has not been measured yet. The daily budget is a shared ceiling, not a per-test estimate. Retries and repairs can increase spend. After the first authorized live run, record the date, exam type, section, models, retry count and printed `cost_usd` here. Sum the three section estimates plus any discarded runs for a full-test estimate. Reconcile unknown or interrupted runs with the provider's usage report.

## Seed batch (R-40)

**Live generation is blocked on this revision.** R-24 is present. R-21 evidence checks, R-22 blind solvers and R-23 bank writes and assembly are missing from the registry. Confirm the R-23 assembly signature and section ID handoff before the first paid run. The batch refuses missing nodes. The offline tests use temporary PostgreSQL transactions and fake answers. They create no reusable seed content.

### Preflight and execution

Run `uv run listening-gen reading batch --help` and `uv run pytest -q apps/pipeline/tests/test_reading_batch.py` first. The tests require a migrated **test** PostgreSQL database. For the paid run, switch to the team's persistent seed database, verify the target and backup, and load the private provider settings described above. Do not log the environment.

Set separate approved cumulative USD limits in the shell variables `ACADEMIC_CAP` and `GENERAL_CAP`. The shared `LLM_DAILY_BUDGET_USD` must also be positive. Academic runs first. The second command runs only if all three Academic drafts are complete.

```sh
uv run listening-gen reading batch --exam-type academic --tests 3 --budget-usd "${ACADEMIC_CAP:?set the approved Academic cap}" &&
uv run listening-gen reading batch --exam-type general --tests 2 --budget-usd "${GENERAL_CAP:?set the approved General cap}"
```

Each invocation targets the specified total for that exam type in this database. It selects unused topics, processes sections 1–3 in order and assembles only validated sections. It never approves or publishes content.

### Recovery and costs

- **Interrupted run** — Repeat the same command against the same database. Stable run IDs identify each slot. The graph resumes from PostgreSQL checkpoints. A committed draft is reused. A Reading advisory lock prevents overlapping batch runs.
- **Exit 1** — Check the last diagnostic. For `needs_human`, review all `reject=` lines privately. Report prompt problems to role B with the run ID and rule IDs. Resolve the issue before restarting. The next invocation replaces the rejected section with an unused topic and keeps the other validated sections. Earlier attempts remain in the cost total.
- **Exit 3** — Inspect the batch cap, the shared UTC-day allowance and provider limits. The requested cap includes previous runs for the requested slots. Repeating the command does not reset spend. The next request must fit at its estimated maximum. If an attempt has no confirmed usage, its conservative reservation remains charged. Reconcile with the provider before increasing a limit.
- **Exit 0** — Record the returned test IDs and verify draft status, exam type, 3 sections and 40 questions per test in the seed database. Give the draft IDs to the review team.

### Live run log

No live sections or draft IDs were produced during implementation. The team credentials, daily spending limit and persistent database target were unavailable. No measured spend, rejects or timings are available.

Append one row per live section attempt group, including rejected replacements. Use the section's `run` ID to associate rejection lines. `attempts` counts solver rounds. `cost_usd` is cumulative for that run ID, so avoid double counting after resume. `seconds` measures the current invocation's section work. Record each assembled `test_id` on its three rows. Keep draft text, answer keys and credentials out of this log.

| Exam | Test | Section | Run ID | Attempts | Reject reasons | needs_human | USD | Seconds | Draft ID |
| --- | ---: | ---: | --- | ---: | --- | ---: | ---: | ---: | --- |
