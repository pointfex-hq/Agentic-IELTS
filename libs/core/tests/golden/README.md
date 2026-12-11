# Listening grading golden cases

These fixtures record expected marks and reason codes for the conventions in
[the grading Rule Book](../../../../docs/rulebook/grading.md) and
[MASTER_CONTEXT §8](../../../../docs/MASTER_CONTEXT.md#8-grading-and-scoring-specification).
The runner creates the shared question models and calls the production grader.
Scoring cases also pass the resulting marks to the production score summary.

From the repository root, run `uv run pytest libs/core/tests/golden -q`.
The normal `make test` and CI pytest runs discover the suite.

On Windows with the local `build/windows-tools` setup, use the same libpq settings
as the full check if Windows Application Control blocks the psycopg binary wheel.

```powershell
$env:Path = "$(Resolve-Path '.\build\windows-tools\postgres\pgsql\bin');$env:Path"
$env:PSYCOPG_IMPL = 'python'
.\.venv\Scripts\python.exe -m pytest libs/core/tests/golden -q
```

## Add a case

1. Find the Rule Book rule and decide the expected result before running the grader.
2. Copy a similar object in `grading_cases.yaml`. Give it a unique, descriptive
   `id`, supply the `rule`, and write a short `note` explaining the expected result.
   The file uses JSON syntax, which is valid YAML 1.2. Use double-quoted strings,
   JSON escapes for invisible characters, and commas between objects.
3. Set `question_type`, `word_limit`, `accepted_answers`, `response`,
   `expected_reason`, and `expected_correct`. A missing response is `null`.
   A text limit contains `max_words` and, when allowed, `allow_number`.
   A choice question uses a null word limit. Its accepted answer is an option key
   and the default options are A, B, C, and D. Supply `options` to use a different set.
4. For multi-select and matching, use aligned lists for accepted keys, responses,
   expected reasons, and expected booleans. Use `allow_reuse` for matching and
   `question_numbers` when the slot order and question number order differ.
   For a scoring case, copy an existing `score` object with one section number per
   slot, optional per-slot question types, and expected summary fields.
   Each type count is `[attempted, correct]`.
5. Run the suite and look for the case ID and rule in any failure. Keep at least
   200 cases and at least three cases for every rule defined in the Rule Book.

When marking behavior changes, update the relevant golden cases in the **same
PR** as the approved change. If an expected result and the current grader
disagree, report the discrepancy for review before changing the rule or grader.

## Open Rule Book questions

The suite records the behavior shipped with L-25 and L-26 where the Rule Book
flags a decision. A number allowance covers one all-digit token, near-miss
thresholds use the shorter normalized form, and both spaced and hyphenated
compound numbers can match after the word-limit check. Curly apostrophes stay
distinct unless listed. An empty choice is blank, and when reuse is disabled the
lowest-numbered matching slot consumes a repeated valid key even if it scores
zero. These cases make any later contract decision visible in the test results.
