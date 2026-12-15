# Content authoring

Read [structure](rulebook/structure.md), [generation](rulebook/generation.md), [grading](rulebook/grading.md) and [MASTER_CONTEXT §9](MASTER_CONTEXT.md).

## Current availability

The pipeline nodes and the internal Streamlit review tool are available. The batch generation CLI (L-17) is not merged yet, so end-to-end generation and assembly remain blocked. Do not bypass the gate with SQL or treat development fixtures as approved content.

## Generate and assemble (pending L-17)

Run these from the repository root with the environment from the README. Confirm the arguments with `--help` after L-17 merges; the task prompt, not this guide, owns them.

```bash
uv run listening-gen --help
uv run listening-gen section --number 1 --topic "library membership"
uv run listening-gen resume <run_id>
uv run listening-gen assemble --sections <section-id>,<section-id>,<section-id>,<section-id>
uv run listening-gen status
```

## Review and publish (available)

Start the internal review tool against the admin API:

```bash
export REVIEW_API_URL=http://localhost:8000
export ADMIN_API_KEY=<admin key>
uv run streamlit run apps/review/app.py
```

The API also needs `AUDIO_URL_SECRET` to sign the short-lived audio links used by the player. Keep this tool on an internal network; never expose the admin key in a learner-facing build.

The tool shows a queue filtered by status and an approved/total counter for each test. For the selected question it shows the stem and options, key, accepted variants, transcript window with the evidence quote, validator report and an audio player starting three seconds before the evidence. Use **Approve** or **Reject** with a fixed reason after checking the key, accepted forms, word limit, options, distractors and evidence. Edited content must be reviewed again.

When the counter reaches 40/40, select a question from that test and use **Publish test**. This calls `POST /admin/tests/{id}/publish`; the API refuses unless all 40 questions are approved. Confirm catalog visibility and that pre-submit responses contain no keys or evidence.

## Editorial procedure

1. Choose original topics, speaker counts and question families from the Rule Book. Record blueprint and prompt versions.
2. Generate through the supported CLI. Listen to the audio and verify transcript, speakers, intelligibility, numbers and natural corrections.
3. Inspect solver and evidence checks. Resolve failures; quotes must match the transcript and timestamps cover the answer-bearing audio. MVP timing is turn-level.
4. Assemble four validated sections into a draft. Check ten questions per section and numbering across all forty.
5. Review every question in the internal tool, then approve or reject it with a reason.
6. Publish with **Publish test** once all forty questions are approved, then verify the learner-facing catalog and answer-leak rules.

Published questions are immutable; corrections require a new version. Human approval does not replace validation. Keep admin credentials private and review access internal. Record test/run identifiers and review decisions for handover.
