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
