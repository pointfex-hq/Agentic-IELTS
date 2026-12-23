# Reading Rule Book

This Rule Book turns the Reading structure, question-writing and marking contracts into rules for authors, validators, graders and human reviewers. The [Reading master context](../../MASTER_CONTEXT_READING.md) defines Reading-specific behaviour. The [platform master context](../../MASTER_CONTEXT.md) defines shared behaviour, including text-answer matching in §8.

| File | Rule IDs | Covers |
| --- | --- | --- |
| [Structure](structure.md) | `RD-STR-nn` | Academic and General Training tests, passage shape, timing and publication |
| [Generation](generation.md) | `RD-GEN-nn` | Original passages, evidence, validation and all sixteen question types |
| [Grading](grading.md) | `RD-GRD-nn` | Deterministic marks, matching reuse, feedback tags and estimated bands |

## Rule IDs

Start each rule definition with a bullet and its bold ID, using the prefix for its file. Cite that ID in prompts, validator findings, tests and review notes. Use a new ID for a new rule. If a rule is retired, retain its ID and mark the rule retired to preserve existing references.

## Local checks

Run from the repository root.

```sh
uv run python scripts/check_rulebook.py
uv run python scripts/check_rulebook.py docs/rulebook/reading
uv run python scripts/check_markdown_links.py
```

The first command checks Listening. The second checks Reading IDs and the exact question-type headings. For a copy of the Reading book in another directory, pass `--reading`. Changes to this Rule Book require the `contract-change` label and owner review under §R14.

## Assumptions

- Use the commissioned blueprint for group sizes. The per-type instructions describe how slots count toward that allocation.
- For General Training Section 1, treat a composite as an editorial collection. The underlying test still follows §R5 text counts and paragraph-label validation.
