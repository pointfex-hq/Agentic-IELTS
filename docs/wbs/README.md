# Reading module kit

Spec-driven plan for the IELTS Reading module (Academic and General Training, full test), as one 3-day sprint.

- `docs/MASTER_CONTEXT_READING.md`: architecture, contracts and rules. The shared picture for every agent.
- `prompts/R-xx.md`: one detailed prompt per task (40 core tasks, 7 stretch). Ids `R-06` and `R-27` are intentionally unused.
- `docs/wbs/reading_wbs_tasks.tsv`: id, day, work package, title, owner, dependencies, hours, done-when.
- `scripts/reading/`: `kickoff.sh`, `assign_issues.sh`, `start_task.sh`, `team.env`.
- `AGENTS.md` and `.github/pull_request_template.md`: updated rules.

## One-time setup (the PM)

1. In the kit folder: `DRY_RUN=0 ./open_kit_pr.sh`. It clones the repository, adds the kit on branch `chore/reading-kit` and opens a PR to `dev` labelled `contract-change`. (Run it without `DRY_RUN=0` first to see what it will do.)
2. Review and squash-merge that PR. After the merge everything is in `dev`.
3. In a checkout of `dev` (`git checkout dev && git pull`): `DRY_RUN=0 ./scripts/reading/kickoff.sh`. It creates the labels, the milestone "Reading sprint (3 days)", one issue per task with the prompt inside, the assignees and the "Depends on" comments. Safe to run again.
4. A teammate who had not accepted the repository invitation stays unassigned. After they accept: `DRY_RUN=0 ./scripts/reading/assign_issues.sh` (or `... assign_issues.sh E` for one role).

## Every teammate, every task

1. `git checkout dev && git pull`
2. `./scripts/reading/start_task.sh R-xx` (creates `feat/R-xx-...` from the latest `dev` and prints the agent instruction)
3. Tell your coding agent: *Read AGENTS.md, docs/MASTER_CONTEXT.md and docs/MASTER_CONTEXT_READING.md, then execute prompts/R-xx.md.*
4. Review the diff, run `make lint test`, push, open a PR to `dev` titled `[R-xx] ...` with `Refs #<issue>` (`Closes` only when every criterion is met).

## Plan

Hours are estimates with an agent. The Listening sprint planned about 100 h; this plan is larger because Reading has two exam types and more question types, so expect some slippage and use the stretch list as a buffer, not a goal.

| Person | D1 | D2 | D3 | Total |
|---|---|---|---|---|
| A Backend lead | 9 | 8 | 7 | 24 |
| B AI/LLM | 9.5 | 9.5 | 8 | 27 |
| C Content pipeline | 6 | 9 | 8 | 23 |
| D Frontend | 8 | 10 | 9 | 27 |
| E Full-stack and QA | 9.5 | 10 | 8 | 27.5 |

Total core plan 128.5 h, stretch 20.5 h. Stretch tasks: R-25 Reading evals in fake mode (solver and explainer); R-36 Passage tools: highlight, notes, text size; R-45 Diagram label completion with generated images; R-46 Practice mode: optional per-passage timer; R-47 Bangla explanations for Reading (lang=bn) evals; R-48 More seed content: 3 extra General Training tests; R-49 Light load smoke test for Reading endpoints.

**Phase 0 (D1 morning):** R-01 (migration), R-02 (schemas) and R-03 (band tables) are the contracts. They merge first; everyone else codes against the contract documents and rebases.

**Critical path:** R-02 -> R-18 -> R-19 -> R-20 -> R-22 -> R-23 -> R-24 -> R-40 -> R-41. Content generation and the human review of generated tests decide the deadline, not the coding. Start R-40 as soon as R-24 is green and review while it runs.

## Risks and how the plan handles them

- Same-day dependencies: tasks code against the contract with `TODO(R-xx)` stubs and rebase.
- Parallel PRs touching shared files: edits to `registry.ts`, `cli.py`, `main.py` are additive; generated files are regenerated, never hand-merged.
- Agents finish "almost": each prompt lists acceptance tests; use `Refs #` unless all are met.
- Listening regressions: every PR must keep the existing Listening tests green.
- Seed library: the target is 3 Academic and 2 General Training drafts and at least 3 published tests after human review.

## Sources used for the domain facts

IDP IELTS Reading scores page (band tables) and the Centennial College IELTS Reading format page (structure and word counts). Re-check the band tables before release (task R-03).
