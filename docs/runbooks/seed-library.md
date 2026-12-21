# Generate the seed library

Use this to produce the first 5 full Listening tests (20 sections) with `listening-gen batch`, check the result, and hand the drafts to reviewers ([L-20](../../prompts/L-20.md)). The batch only generates and assembles **draft** tests. It never approves or publishes anything; people do that in the review tool.

Run every command from the repository root.

## Before you start

- **Audio needs ffmpeg and an audio store.** `synthesize_audio` exports MP3 with `ffmpeg`, which the pipeline image installs. Outside that image, install it and check `ffmpeg -version`. Files go to the store chosen by `AUDIO_STORE` (`local` by default; `s3` needs the `S3_*` settings), which must be the store the API serves audio from.
- **Keys go in `.env`, never in git.** Set `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL_GENERATOR` and `LLM_MODEL_VALIDATOR`, plus `TTS_PROVIDER` and `TTS_API_KEY` (next point). ASR keys are not needed: the transcript is timed from the TTS output. Load them with `set -a && . ./.env && set +a`.
- **Choose the voices.** `google_cloud_text_to_speech` is the simplest choice. Create an API key in a Google Cloud project that has billing and the Cloud Text-to-Speech API enabled, restrict the key to that API, and put it in `TTS_API_KEY`. `elevenlabs` also works, but its account needs British, Australian and North American voices, at least two female and two male each. Both `section` and `batch` check this first and name any voices that are missing, before they spend anything.
- **Check the LLM provider's own limits.** The free Groq tier allows 8,000 tokens a minute and 200,000 tokens a day for `openai/gpt-oss-120b` (seen in December 2026). In our trials a section that needed both retries used about 55,000 tokens, so plan for about 4 sections a day, or roughly a week for 20. A paid tier has higher limits. On the free tier use `--concurrency 1`. The pipeline waits out the per-minute limit by itself and stops with exit code 3 at the daily one.
- **Set `LLM_DAILY_BUDGET_USD`.** Without it, nothing limits spend. With it, every model you use needs a price in `LLM_PRICES` (`libs/core/listening_core/config.py`), or each call is refused as over budget.
- **Prepare the database.** Run `make db-up` and `make db-migrate`, then take a backup ([restore-database](restore-database.md)).
- **Check the topics.** `apps/pipeline/seed/topics.yaml` needs at least 5 topics per section. Test *k* takes the *k*-th topic of each section, in file order. Each topic is tagged with its accent profile, and every test must mix at least two accents (R-STR-15). The batch refuses a plan that breaks either rule, or that uses a topic twice.

## 1. Dry run with `--fake`

`--fake` replaces the script, audio, question and validator steps with placeholder content. Planning, the script checks, transcript storage, evidence checks, saving and assembly stay real. It makes no LLM or TTS calls and costs nothing.

Run it against a throwaway database, so the fake drafts never reach the review queue:

```bash
set -a && . ./.env && set +a
docker compose exec db createdb -U ielts ielts_seed_dryrun
export DATABASE_URL="${DATABASE_URL%/*}/ielts_seed_dryrun"
make db-migrate
uv run listening-gen batch --tests 5 --concurrency 4 --fake --report /tmp/seed-dry-run.md
uv run listening-gen batch --tests 5 --concurrency 4 --fake --report /tmp/seed-dry-run.md   # again
docker compose exec db dropdb -U ielts ielts_seed_dryrun
```

You should see:

- **First run:** exit code 0, `tests assembled 5/5`, and a summary line plus run ID for each of the 20 sections. The report opens with a **Fake dry run** banner, and the tests are titled `[FAKE] Listening Test 1` to `5`.
- **Second run:** no new runs and the same five test IDs. That proves resume works.

## 2. Real run

```bash
set -a && . ./.env && set +a
uv run listening-gen batch --tests 5 --concurrency 4   # --concurrency 1 on a free LLM tier
```

For each test the batch starts 4 section runs, at most `--concurrency` at a time (1 to 8). When all four sections of a test are `validated`, it assembles them into a draft test called `Listening Test N`. Every run rewrites `docs/reports/seed-library.md` and prints the same summary to the terminal. Use `--report PATH` to write it somewhere else.

| Exit code | Meaning | What to do |
|---|---|---|
| 0 | All tests assembled | Check the report (step 4) |
| 1 | Some sections are unfinished, or another batch holds the lock | Read the report; rerun, or fix `needs_human` sections (step 3) |
| 2 | Bad plan (for example too few topics), or TTS, audio store or ffmpeg not set up | Read the message; nothing was generated and no LLM call was made |
| 3 | Daily LLM budget, or the LLM provider's own daily limit, used up | Rerun the same command later: the budget resets at midnight UTC, and the log says how long the provider asks to wait |

## 3. Stop, resume and fix

- **Resume.** It is always safe to stop the batch (Ctrl-C, crash, budget) and run the same command again. A `validated` section is never generated twice. A `running` or `failed` run resumes from its last checkpoint, and an assembled test is found again, not rebuilt. Only one batch can run at a time.
- **Budget and provider limit.** When either runs out, sections not yet started are skipped. Sections already running continue until they finish or reach the budget themselves, and they stay resumable. The report shows `Stopped by an LLM budget or limit: yes`.
- **Keep the topic order.** Do not reorder or rename topics in `topics.yaml` in the middle of a batch: runs are found again by section and topic. To add topics, append them at the end.
- **`needs_human` sections.** These failed their checks after all retries. A retry rewrites only the groups that were rejected. Expect some of these: the validator is strict on purpose. The batch leaves them alone, because regenerating them automatically would pay again for the same failure.
  1. Read the reject reasons in the report.
  2. Regenerate the section with its exact topic from the report: `uv run listening-gen section --number N --topic "<topic>"`.
  3. Rerun the batch. It picks up the validated run and assembles the test.

## 4. What to check

In `docs/reports/seed-library.md`:

- **Completion:** Tests assembled is 5 / 5 and Sections validated is 20 / 20.
- **Cost:** Total LLM cost is in line with the budget. Investigate any section whose cost is far above the others. The report counts LLM calls only; check TTS usage in the TTS provider's console.
- **Average retries:** above about 1 means the prompts struggle. Look at the sections with the most retries.
- **Reject rate by reason:**
  - A high `solver_mismatch` or `ambiguous` rate points at question writing.
  - A high `evidence_not_found` or `copies_transcript` rate points at the evidence step.
  - Raise either pattern with the prompt owners before generating more.
- **Spot check:** listen to one section of each test. Confirm the accent and speakers sound right and the audio is not cut off.

## 5. Hand-off to reviewers (L-20)

1. Commit the regenerated `docs/reports/seed-library.md` in a PR to `dev`. It must not carry the Fake dry run banner.
2. Send reviewers the **Tests** table from the report, which lists the test IDs.
3. Reviewers open the review tool (`uv run streamlit run apps/review/app.py`, see the [authoring guide](../authoring-guide.md)) and follow `docs/review/REVIEW_GUIDE.md` (L-20).
4. Each test stays a draft until all 40 of its questions are approved and a reviewer publishes it there.
