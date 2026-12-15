# Content authoring

Read [structure](rulebook/structure.md), [generation](rulebook/generation.md), [grading](rulebook/grading.md) and [MASTER_CONTEXT §9](MASTER_CONTEXT.md).

## Availability gate

This dev base has pipeline nodes but no `apps/pipeline/cli.py`, registered `listening-gen` command or `apps/review/app.py`. End-to-end generation, assembly and review are blocked on L-17/L-18. Do not bypass the gate with SQL or treat development fixtures as approved content.

The commands below come from the L-17 and L-18 task prompts. Verify each one against `--help` and the merged review-tool documentation before using it; the prompts, not this guide, own their arguments.

Run these from the repository root with the environment from the README.

```bash
# Pending L-17: confirm the executable and help output after merge.
uv run listening-gen --help
uv run listening-gen section --number 1 --topic "library membership"
uv run listening-gen resume <run_id>
uv run listening-gen assemble --sections <section-id>,<section-id>,<section-id>,<section-id>
uv run listening-gen status
```

```bash
# Pending L-18: start the internal review tool against the admin API.
export REVIEW_API_URL=http://localhost:8000
export ADMIN_API_KEY=<admin key>
uv run streamlit run apps/review/app.py
```

The API also needs `AUDIO_URL_SECRET` to sign the short-lived audio links used by the player. Keep this tool on an internal network; never expose the admin key in a learner-facing build.

## Editorial procedure once dependencies merge

1. Choose original topics, speaker counts and question families from the Rule Book. Record blueprint and prompt versions.
2. Generate through the supported CLI. Listen to the audio and verify transcript, speakers, intelligibility, numbers and natural corrections.
3. Inspect solver and evidence checks. Resolve failures; quotes must match the transcript and timestamps cover the answer-bearing audio. MVP timing is turn-level.
4. Assemble four validated sections into a draft. Check ten questions per section and numbering across all forty.
5. In the internal review tool, inspect keys, accepted forms, word limits, options, distractors and evidence. Replay audio and reject ambiguous or unsupported answers with a reason. Re-review edited content.
6. Approve all forty questions, then publish through the admin workflow. Confirm catalog visibility and that pre-submit responses contain no keys or evidence.

Published questions are immutable; corrections require a new version. Human approval does not replace validation. Keep admin credentials private and review access internal. Record test/run identifiers and review decisions for handover.
