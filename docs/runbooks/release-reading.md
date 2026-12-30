# Reading module release checklist (`dev` -> `main`)

> **Governance (§15, §R14):** Only the PM merges `dev` into `main` and pushes the release tag. Do not merge to `main` or push tags directly from a feature branch; complete this checklist on `dev` and hand it to the PM.

## Proposed release metadata

- **Proposed tag:** `v0.2.0-reading`
- **Base / target:** `dev` -> `main`
- **Database migration head:** revision `0004` (file `0004_reading_module.py`)
- **Reference docs:** [MASTER_CONTEXT.md](../MASTER_CONTEXT.md), [MASTER_CONTEXT_READING.md](../MASTER_CONTEXT_READING.md), [deploy.md](deploy.md), [rollback.md](rollback.md)

## Release checklist

Tick each item with concrete evidence (CI run URL, commit SHA, or command output) on the final integrated `dev` commit before handing off to the PM. Open work is listed by task ID and issue number; an item is open while its issue is open (`gh issue list --label reading`).

- [ ] **1. CI green on `dev`**
  - *Required:* `CI/python (ruff, mypy, pytest)`, `CI/web (eslint, tsc, vitest, build)`, `Listening E2E/playwright`, `Dependency audit`, `scripts/check_markdown_links.py`, and `scripts/check_rulebook.py` (for both Listening and `docs/rulebook/reading`) all green on the release candidate `dev` commit.
  - *Where to find the evidence:* CI and Listening E2E run on every push to `dev`. `Dependency audit` runs only on pull requests, so take its result from the `dev` -> `main` release PR.
  - *Current status:* To be recorded on the final integrated `dev` commit. The unpatched `pillow 13.0.0` advisory (`CVE-2026-137940`) is allowlisted on `dev` (#231); the real upgrade stays open in #212.
- [ ] **2. All blocker bugs closed**
  - *Required:* All Reading P0/blocker issues from the team bug bash (`R-43`) closed and verified on `dev`.
  - *Current status:* The bug bash `R-43` (#202) has not run. Backend, pipeline and learner UI tasks are merged on `dev`. Still open before the bug bash:
    - Review tool: `R-39` (#198). The tool is merged (#247), but the admin API returns only the evidence paragraph, not the full passage, so a NOT GIVEN answer cannot be fully checked. This needs a `contract-change` PR before `R-41`.
    - Content: `R-40` (#199, draft PR #239) and `R-41` (#200)
  - *Not blocking (stretch):* `R-25` (#204), `R-36` (#205), `R-45` (#206), `R-46` (#207), `R-47` (#208), `R-48` (#209), `R-49` (#210).
- [ ] **3. Migration `0004` tested on a copy of the real database**
  - *Required:* Restore a copy of the target database into an isolated database per [restore-database.md](restore-database.md), run `alembic -c apps/api/alembic.ini upgrade head`, and verify existing Listening rows (`tests.module = 'listening'`, `user_*_stats.module = 'listening'`), all 8 Reading `question_type` enum values, and constraints stay intact.
  - *Current status:* Migration `0004` is merged on `dev` (#213). Upgrade, safe downgrade guard (refuses when Reading data exists), 8 Reading enum inserts, and Listening data-preservation checks pass on PostgreSQL 16 in CI (`libs/core/tests/db/test_migrations.py`, `test_constraints.py`). Production/staging DB-copy rehearsal still required before cutover.
- [ ] **4. Environment variables set in the target environment**
  - *Required:* The operator confirms `READING_EXAM_SECONDS` and `READING_GRACE_SECONDS` for the target environment. `infra/compose.staging.yml` does not pass them, so set them on the `api` service in the `DEPLOY_OVERRIDE` file (see [deploy.md](deploy.md)). When they are not set, the API uses `3600` and `10`.
  - *Current status:* Documented in `.env.example`, together with the optional pipeline variable `LLM_MODEL_VALIDATOR_ALT`. The beta build is wired: `infra/compose.beta.yml` passes both `READING_*` variables to `migrate` and `api`. The target environment is not confirmed yet.
- [ ] **5. At least 3 published Reading tests**
  - *Required:* At least 3 original Reading tests (covering Academic and General Training) generated, human-reviewed (`POST /api/v1/admin/questions/{id}/approve` for all 40 questions), and published (`POST /api/v1/admin/tests/{id}/publish` with 3 linked passages each).
  - *Current status:* Pending `R-40` (#199, seed library generation) and `R-41` (#200, human review and publication of at least 2 Academic and 1 General Training test).
- [ ] **6. Reading feedback (`R-26`) works through the API**
  - *Required:* `GET /api/v1/attempts/{id}/feedback` returns Reading explanations for a submitted Reading attempt.
  - *Current status:* Merged on `dev`: the worker, prompts and tests (#229), the API contract (#232) and the feedback page (#249). Covered by `apps/api/tests/test_reading_feedback.py` in CI. Explanations from a real LLM provider are not checked yet. Tick on the final integrated `dev` commit.
- [ ] **7. Reading E2E tests green**
  - *Required:* Playwright Reading end-to-end suite (`R-37`) passes on `dev` covering catalog filtering, split-screen session, 60-minute timer, autosave, submit, band display, and evidence highlight.
  - *Current status:* `apps/web/e2e/reading.pw.ts` (#252) runs in the `Listening E2E/playwright` job. Tick on the final integrated `dev` commit.
- [ ] **8. Listening smoke test and E2E green**
  - *Current status:* Both workflows run on every push to `dev`. Record the CI and Listening E2E run URLs of the final integrated `dev` commit here.
- [ ] **9. Runbooks updated and link/Rule Book checks passing on `dev`**
  - *Required:* `R-42` merged to `dev` with [deploy.md](deploy.md), [rollback.md](rollback.md), [regenerate-api.md](regenerate-api.md), [restore-database.md](restore-database.md), and [validate-docs.md](validate-docs.md) verified, `scripts/check_markdown_links.py` passing, and `scripts/check_rulebook.py` passing for both Listening and `docs/rulebook/reading`.
  - *Interim evidence:* `R-42` (#220) and `R-05` (#211) are merged. On `dev` commit `02044c6` the link check reports 0 errors, and the Rule Book check passes for Listening (171 rules) and Reading (52 rules). Re-verify on the final `dev` SHA.
- [ ] **10. Rollback plan documented and verified on `dev`**
  - *Required:* [rollback.md](rollback.md) and [restore-database.md](restore-database.md) merged on `dev`, matching the `0004` downgrade guard in #213 (refusing downgrade while Reading rows exist and documenting `pg_restore` recovery).
  - *Interim evidence:* `R-42` is merged (#220). The text matches the `0004` downgrade guard (#213): on a test database the downgrade to `0003` works without Reading rows and is refused with one. The rehearsal on a copy of the real database is item 3. Re-verify on the final `dev` SHA.

## Beta build verification (`make beta-up`)

Run on a host with Docker Compose and `.env` configured (including `make env-secrets` and at least one published Reading test in the local database):

```bash
make beta-up
curl -fsS http://localhost:3000/ > /dev/null
docker compose --env-file .env -f docker-compose.yml -f infra/compose.beta.yml exec -T api \
  python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/ready', timeout=3)"
```

The beta stack does not publish the API port, so the API readiness check runs inside the `api` container. No output and exit code 0 mean it is ready.

Then verify end to end in the browser at `http://localhost:3000`:

1. Sign in as a learner and confirm `GET /api/v1/tests?module=reading` lists the published Reading tests (Academic and General Training) while `GET /api/v1/tests` continues to list Listening tests.
2. Start a Reading exam attempt (`POST /api/v1/attempts`) and confirm all 3 passages load with a single 60-minute countdown timer (`READING_EXAM_SECONDS`) and no audio controls.
3. Save answers across passages, submit (`POST /api/v1/attempts/{id}/submit`), and confirm the result shows the raw score, estimated band from the exam-type table, and post-submit text evidence quotes.
4. Check `GET /api/v1/me/progress?module=reading` and `GET /api/v1/me/recommendations?module=reading` stay isolated from Listening stats.
5. Run `make beta-stop` when finished (or `make beta-share` for a short team bug-bash session; see [beta/README.md](../beta/README.md)).

## Release notes template (`v0.2.0-reading`)

### What is new
- **IELTS Reading module (Academic and General Training):** 3-passage, 40-question Reading tests in both Exam (single 60-minute timer + 10 s grace period) and Practice (1–3 sections, untimed) modes.
- **Database schema (`0004_reading_module`):** Module and exam-type support on `tests`, `passages` table linked from `sections.passage_id`, nullable `sections.audio_id`, and per-module stats keys on `user_type_stats` and `user_error_stats`.
- **Exam-type band estimation:** Separate IDP-verified Academic and General Training raw-to-band conversion tables (`band_tables/reading_academic.json`, `band_tables/reading_general.json`) alongside Listening (`band_tables/listening.json`).
- **Module-aware Learner & Admin APIs:** Module/exam-type catalog filters, Reading attempts with `PassagePublic` payloads, post-submit `TextEvidence`, module-isolated progress and recommendations, and Reading admin review/publish enforcement (40 approved questions + 3 different passages that match the exam type and section).
- **Operations & CI:** Updated deploy, rollback, restore, API regeneration, and validation runbooks plus CI Rule Book validation.

### Known issues / limitations (v1)
- Reading passage text cannot be edited in-place through the admin API (regenerate the passage instead).
- Diagram label completion images (`R-45`), passage highlight/notes (`R-36`), and optional practice per-passage timer (`R-46`) are stretch items outside v1.
- Diagram label questions show no answer input until `R-45`, so do not publish a test that contains them.
- Saving answers has no rate limit, for Listening or Reading (see #192).
- Band estimates are labelled **Estimated** (derived from published average raw-to-band tables) and are computed only for full 40-question attempts.
- *(Update before tagging with any remaining non-blocker items from the `R-43` bug bash and the state of the `pillow` upgrade in #212.)*

## PM handoff steps (for PM execution only)

Once every box above is checked on `dev` (the `Dependency audit` part of item 1 is confirmed in step 2):

1. Open a pull request from `dev` to `main` titled `Release: dev → main (v0.2.0-reading)`, with the release notes above as its description.
2. Wait until every check on it is green, including `Dependency audit`.
3. Merge it with a **merge commit** (no squash, no rebase). Do not delete `dev`.
4. Tag the merge commit on `main` and push only the tag:

```bash
git fetch origin
git log -1 --oneline origin/main   # must be the release merge commit
git tag -a v0.2.0-reading origin/main -m "Release v0.2.0-reading: IELTS Reading module"
git push origin v0.2.0-reading
```
