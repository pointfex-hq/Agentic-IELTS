<!-- Title: [L-xx] Task title. Branch: feat/L-xx-short-name. Base branch: dev (never main). See docs/MASTER_CONTEXT.md §15. -->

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
- [ ] `make lint test` passes locally
- [ ] Tests added or updated for this change
- [ ] Changes stay inside the task's file scope (anything else is explained above)
- [ ] No secrets, keys or real `.env` values committed
- [ ] No LLM calls in grading, scoring or session logic
- [ ] No `correct_answer` / `accepted_answers` / `evidence` exposed before submit
- [ ] Docs / generated files updated (`make openapi`, `make schema`, `make gen-api`) if needed
- [ ] I have read the whole diff and can explain every changed file

Closes #
