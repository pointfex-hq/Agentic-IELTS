<!-- Title: [L-xx] or [R-xx] Task title. Branch: feat/<id>-short-name. Base branch: dev (never main). See docs/MASTER_CONTEXT.md §15 and docs/MASTER_CONTEXT_READING.md §R14. -->

## What
<!-- What changed, in a few bullets a junior teammate can follow. -->

## Why
<!-- Which task / problem this solves. -->

## How tested
<!-- Commands you ran and what you checked by hand. Ideally: how to verify in 3 commands. -->

## Assumptions
<!-- Anything missing from the contracts that you decided conservatively. "None" if none. -->

## Contract changes (yes/no)
<!-- If yes: add the `contract-change` label, list who is affected and request review from the contract owner. -->

## Checklist
- [ ] PR targets `dev` (only the PM merges `dev` into `main`)
- [ ] `make lint test` passes locally and all existing Listening tests are still green
- [ ] Tests added or updated for this change
- [ ] Changes stay inside the task's file scope (anything else is explained above)
- [ ] No secrets, keys or real `.env` values committed
- [ ] No LLM calls in grading, scoring or session logic
- [ ] No `correct_answer` / `accepted_answers` / `evidence` / `distractor_note` exposed before submit
- [ ] Generated files regenerated, not hand-merged (`make openapi`, `make schema`, `make gen-api`)
- [ ] Every acceptance criterion of the task is met, or the gaps are listed above and the issue link below is `Refs`
- [ ] I have read the whole diff and can explain every changed file

Refs #
<!-- Use "Closes #<issue>" instead only when the task is fully done. -->
