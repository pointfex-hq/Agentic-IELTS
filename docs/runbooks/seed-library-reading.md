# Generate a Reading seed test

Run these commands from the repository root with Python 3.12 and uv. Use a development database. Keep provider keys, learner data, draft questions and answer keys out of shared logs.

## Check the pipeline offline

Run `make setup` once. The focused smoke tests use `FakeLLMClient` and need no provider key. `test_draft` also needs PostgreSQL (`make db-up` and `DATABASE_URL`) and is skipped without it. Its writes are rolled back.

```sh
uv run pytest -q apps/pipeline/tests/test_reading_pipeline_smoke.py
uv run listening-gen reading section --exam-type academic --section 1 --fake
uv run listening-gen reading section --exam-type general --section 2 --fake
```

The CLI examples exercise the section entry point. With no canned responses they can return a stub status. Unset `DATABASE_URL` for in-memory CLI checkpoints. The tests supply canned responses, exercise both three-section blueprints, check retry feedback, save and assemble the sections with the real pipeline nodes and validate the stored test against `ReadingTestContent`.

All generation, validation and bank nodes are registered. The live runner refuses incomplete registries before spending money.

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

This manual `llm-live` command refuses CI execution. The preview uses the configured provider and incurs charges. It pauses before the bank write. Budget accounting still writes to PostgreSQL. Adding `--save` starts a **new paid run** and persists the section only after the solver passes. It prints a `run_id` first, and the `section_id` once the section is saved.

A `--save` run keeps a checkpoint in PostgreSQL after every step. If it stops for any reason, such as a lost connection or the daily budget, do not start again. Continue it, and only the unfinished steps are paid for:

```sh
uv run python apps/pipeline/scripts/reading_live_run.py --resume RUN_ID
```

## Build one draft test

For an offline draft of just one exam type, run the corresponding test case.

```sh
uv run pytest -q 'apps/pipeline/tests/test_reading_pipeline_smoke.py::test_draft[academic]'
uv run pytest -q 'apps/pipeline/tests/test_reading_pipeline_smoke.py::test_draft[general]'
```

For a database draft, choose one exam type for all three sections.

```sh
uv run listening-gen reading assemble --help
for section in 1 2 3; do
  uv run python apps/pipeline/scripts/reading_live_run.py --exam-type general --section "$section" --save || break
done
```

Take the three printed `section_id` values, or find them again with `uv run listening-gen status`, and assemble them:

```sh
uv run listening-gen reading assemble --sections SECTION_1 SECTION_2 SECTION_3
```

A refusal lists every broken rule and changes nothing. A section can be used in one test only. Assembly copies the three sections into the new draft. The three single-section drafts stay in the bank as the record of each run: review the assembled draft, not those. Check for one Reading draft with 13, 13 and 14 questions numbered 1–40, and 2,150–2,750 passage words in total. Leave publication to human review.

## Interpret the output

- `plan` gives the topic, genre, target range and group allocation. Compare `word_count` with that range. See [§R2 and §R8](../MASTER_CONTEXT_READING.md).
- Read each `violation` and `feedback` line. Bracketed rule IDs identify the failed check. A missing count or a solver that did not run is not a pass.
- `solver` gives the verdict. `retries` counts question regeneration attempts. The writer's passage retry is separate.
- On `needs_human`, stop assembly. Inspect the flagged prompts, quotes and solver feedback privately. Send the rule IDs and run details to the content reviewer. Correct the underlying issue and generate a replacement section after review. Never promote rejected questions manually.
- Exit code 0 indicates a successful preview or save. Check `status` to distinguish them. A nonzero exit means the section must not be used for assembly.

## Cost log

Fake runs cost USD 0 in provider fees. Live cost has not been measured yet. The daily budget is a shared ceiling, not a per-test estimate. Retries and repairs can increase spend. After the first authorized live run, record the date, exam type, section, models, retry count and printed `cost_usd` here. Sum the three section estimates plus any discarded runs for a full-test estimate. Reconcile unknown or interrupted runs with the provider's usage report.

## Seed batch (R-40)

The batch uses the registered evidence checks, blind solvers and bank writer. It assembles each test from the three section drafts linked to its generation runs. The offline tests roll back their PostgreSQL writes and create no reusable seed content.

### Preflight and execution

Run `uv run listening-gen reading batch --help` and `uv run pytest -q apps/pipeline/tests/test_reading_batch.py` first. The tests require a migrated **test** PostgreSQL database. For the paid run, switch to the team's persistent seed database, verify the target and backup, and load the private provider settings described above. Do not log the environment.

Set separate approved cumulative USD limits in the shell variables `ACADEMIC_CAP` and `GENERAL_CAP`. The shared `LLM_DAILY_BUDGET_USD` must also be positive. Academic runs first. The second command runs only if all three Academic drafts are complete.

Use Bash to keep a private copy of each section summary and its rejection notes outside the repository. Keep these logs private even if generation stops early.

```bash
umask 077
set -o pipefail
log_dir=$(mktemp -d "$HOME/r40.XXXXXXXX") || exit 1
echo "Private run logs in $log_dir"
uv run listening-gen reading batch --exam-type academic --tests 3 --budget-usd "${ACADEMIC_CAP:?set the approved Academic cap}" 2>&1 | tee "$log_dir/academic.log" &&
uv run listening-gen reading batch --exam-type general --tests 2 --budget-usd "${GENERAL_CAP:?set the approved General cap}" 2>&1 | tee "$log_dir/general.log"
```

Each invocation targets the specified total for that exam type in this database. It selects unused topics, processes sections 1–3 in order and assembles only validated sections. It never approves or publishes content.

### Recovery and costs

- **Interrupted run** — Repeat the same command against the same database. Stable run IDs identify each slot. The graph resumes from PostgreSQL checkpoints. A committed draft is reused. A Reading advisory lock prevents overlapping batch runs.
- **Exit 1** — Check the last diagnostic before retrying.
  - **Writer or solver rejection.** Exhausted passage, question or solver retries stop the batch with `needs_human`. Record that run separately with its cost, seconds, solver attempts, `needs_human=1`, bracketed rule IDs from the matching `reject=` lines and no draft ID. Zero solver attempts means the writer failed before the first solver round. Review the private notes and report prompt problems to role B. Once resolved, repeat the commands above. The batch replaces only the rejected slot with an unused topic and a new run ID. Earlier charges still count. Keep the rejected row when recording the replacement.
  - **Assembly refusal.** Three validated sections can fail a whole-test rule. For example, three 712-word passages total 2,136 words, below the 2,150–2,750 range. A plain restart retries assembly without regenerating these sections. Review the rule and the three printed `run`, `section` and `word_count` lines. For a length failure, choose a short section if the total is low or a long section if it is high. Check the remaining budget and use **one** of those run IDs with the same exam, target count and cumulative cap. For example, in the same Bash session as the Academic run, use

    ```bash
    read -r -p "Run ID to replace: " run_id
    uv run listening-gen reading batch --exam-type academic --tests 3 \
      --budget-usd "${ACADEMIC_CAP:?set the approved Academic cap}" \
      --replace-run "${run_id:?enter one refused run ID}" 2>&1 | tee -a "$log_dir/academic.log"
    ```

    The batch rechecks the refusal, keeps the other two sections and generates one replacement on an unused topic. It retains the earlier cost and continues to later tests if assembly succeeds. Keep the original log row with the assembly rule and no assembled draft ID. Record the replacement separately. If assembly refuses again, review the new counts before authorizing another replacement. For an interrupted replacement, resume **without** `--replace-run`. An old run ID or a completed draft cannot be used to replace another section.
- **Exit 3** — A budget or provider limit leaves the section `running`. Resume the same run ID and topic by repeating the commands once capacity is available. Inspect the batch cap, the shared UTC-day allowance and provider limits. The requested cap includes previous runs for the requested slots. Repeating the command does not reset spend. The next request must fit at its estimated maximum. If an attempt has no confirmed usage, its conservative reservation remains charged. Reconcile with the provider before increasing a limit.
- **Exit 0** — Record the returned test IDs and verify draft status, exam type, 3 sections and 40 questions per test in the seed database. Give the draft IDs to the review team.

### Live run log

No live sections or draft IDs were produced during implementation. The team credentials, daily spending limit and persistent database target were unavailable. No measured spend, rejects or timings are available.

Append one row per live section attempt group, including rejected replacements. Use the section's `run` ID to associate rejection lines. `attempts` counts solver rounds. `cost_usd` is cumulative for that run ID, so avoid double counting after resume. `seconds` measures the current invocation's section work. Record each assembled `test_id` on its three rows. Keep draft text, answer keys and credentials out of this log.

| Exam | Test | Section | Run ID | Attempts | Reject reasons | needs_human | USD | Seconds | Draft ID |
| --- | ---: | ---: | --- | ---: | --- | ---: | ---: | ---: | --- |
