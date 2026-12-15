# Contributing

Claim one issue with its owner. Read [AGENTS.md](AGENTS.md), [MASTER_CONTEXT](docs/MASTER_CONTEXT.md), the issue's task prompt and relevant Rule Book sections.

Start from updated `dev`: `git switch dev`, `git pull --ff-only`, then `git switch -c feat/L-xx-short-name`. One issue per PR. Target `dev`, never `main`; only the PM merges dev into main. Never force-push shared branches.

Give a coding agent the prompt and repository guidance. Require a file-by-file plan citing MASTER_CONTEXT sections. Review scope before edits and read the whole diff. Do not invent missing contracts or copy unmerged dependency implementations.

## PR checklist

- Add tests and run `make lint test` plus focused checks.
- Run `uv run python scripts/check_markdown_links.py` for documentation.
- Check secrets, answer leakage and accidental generated-file changes.
- Update documentation and the issue checklist honestly.
- Use task-prefixed commits, e.g. `L-49: document onboarding`.
- Open a draft PR to dev; use the task title and What / Why / How tested / Assumptions / Contract changes (yes/no).
- End the description with `Closes #` followed by the real issue number.

Obtain one review from someone other than the author. Explain risks and reproducible failures. Reviewers should distinguish blockers from suggestions; authors should answer comments and rerun affected checks. CI must pass before squash merge. Never merge a diff you cannot explain.

## Contract changes

MASTER_CONTEXT §15 defines contracts and owners. Changes require the `contract-change` label, an affected-consumers note and owner review. Coordinate before editing. Never modify an applied migration. L-49 changes no contracts.

L-49 scope exception: the requester explicitly authorized `scripts/check_markdown_links.py`, its tests and the CI wiring outside the original documentation scope. The dependency-free checker checks local inline Markdown targets, not external availability or heading fragments.
