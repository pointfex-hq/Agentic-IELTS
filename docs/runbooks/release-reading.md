# Reading module release checklist (`dev` -> `main`)

> **Governance (§15, §R14):** Only the PM merges `dev` into `main` and pushes the release tag. Do not merge to `main` or push tags directly from a feature branch; complete this checklist on `dev` and hand it to the PM.

## Proposed release metadata

- **Proposed tag:** `v0.2.0-reading`
- **Base / target:** `dev` -> `main`
- **Database migration head:** `0004_reading_module`
- **Reference docs:** [MASTER_CONTEXT.md](../MASTER_CONTEXT.md), [MASTER_CONTEXT_READING.md](../MASTER_CONTEXT_READING.md), [deploy.md](deploy.md), [rollback.md](rollback.md)

## Release checklist

Tick each item with concrete evidence (CI run URL, commit SHA, or command output) on the final integrated `dev` commit before handing off to the PM.

- [ ] **1. CI green on `dev`**
  - *Required:* `CI/python (ruff, mypy, pytest)`, `CI/web (eslint, tsc, vitest, build)`, `Listening E2E/playwright`, `Dependency audit`, `scripts/check_markdown_links.py`, and `scripts/check_rulebook.py` (for both Listening and `docs/rulebook/reading`) all green on the release candidate `dev` commit.
  - *Current status (pre-integration):* `R-01` (#213), `R-02` (#222), `R-03` (#214), `R-14` (#226), `R-16` (#223), `R-17` (#227), `R-18` (#224), `R-19` (#230), and `R-26` (#229) are merged on `dev`; backend Reading stack PRs (`R-09` #215, `R-38` #216, `R-10` #217, `R-11` #218, `R-13` #219, `R-42` #220) are rebased cleanly on `dev` with CI verified. Pre-existing `Dependency audit` advisory on `pillow 13.0.0` (`CVE-2026-137940`) in `dev`'s `uv.lock` must be resolved or allowlisted before release.
- [ ] **2. All blocker bugs closed**
  - *Required:* All Reading P0/blocker issues from the team bug bash (`R-43`) closed and verified on `dev`.
  - *Current status:* Pending merge of remaining Reading WBS PRs (`R-04`, `R-05`, `R-07`, `R-09`–`R-13`, `R-15`, `R-20`–`R-24`, frontend `R-28`–`R-37`, seed library `R-40`–`R-41`) and execution of `R-43`.
- [ ] **3. Migration `0004` tested on a copy of the real database**
  - *Required:* Restore a copy of the target database into an isolated database per [restore-database.md](restore-database.md), run `alembic -c apps/api/alembic.ini upgrade head`, and verify existing Listening rows (`tests.module = 'listening'`, `user_*_stats.module = 'listening'`), all 8 Reading `question_type` enum values, and constraints stay intact.
  - *Current status:* Migration `0004` is merged on `dev` (#213). Upgrade, safe downgrade guard (refuses when Reading data exists), 8 Reading enum inserts, and Listening data-preservation checks pass on PostgreSQL 16 in CI (`libs/core/tests/db/test_migrations.py`, `test_constraints.py`). Production/staging DB-copy rehearsal still required before cutover.
- [x] **4. Environment variables documented and wired for beta/staging**
  - *Evidence:* `.env.example` lists `READING_EXAM_SECONDS` (default `3600`), `READING_GRACE_SECONDS` (default `10`), and `LLM_MODEL_VALIDATOR_ALT` (optional). `infra/compose.beta.yml` forwards `READING_EXAM_SECONDS` and `READING_GRACE_SECONDS` into `migrate` and `api`. Target staging/production override must still be confirmed by the operator before deploy.
- [ ] **5. At least 3 published Reading tests**
  - *Required:* At least 3 original Reading tests (covering Academic and General Training) generated, human-reviewed (`POST /api/v1/admin/questions/{id}/approve` for all 40 questions), and published (`POST /api/v1/admin/tests/{id}/publish` with 3 linked passages each).
  - *Current status:* Pending `R-40` (Reading seed library generation) and `R-41` (human review and publication).
- [x] **6. Reading feedback worker (`R-26`) merged and verified**
  - *Evidence:* `R-26` (#229, commit `dd1cefd`) is merged on `dev`, adding `reading_explainer.v1.md`, `reading_tag.v1.md`, `TextEvidence` context building in `worker.py`, and `apps/api/tests/test_reading_feedback.py`.
- [ ] **7. Reading E2E tests green**
  - *Required:* Playwright Reading end-to-end suite (`R-37`) passes on `dev` covering catalog filtering, split-screen session, 60-minute timer, autosave, submit, band display, and evidence highlight.
  - *Current status:* Pending `R-37` merge.
- [x] **8. Listening smoke test and E2E green**
  - *Evidence:* `Listening E2E/playwright` and all existing Listening API/core/pipeline pytest suites pass unchanged across the Reading backend stack. Re-verify on the final integrated `dev` SHA.
- [ ] **9. Runbooks updated and link/Rule Book checks passing on `dev`**
  - *Required:* `R-42` (#220) merged to `dev` with [deploy.md](deploy.md), [rollback.md](rollback.md), [regenerate-api.md](regenerate-api.md), [restore-database.md](restore-database.md), and [validate-docs.md](validate-docs.md) verified, `scripts/check_markdown_links.py` passing, and `scripts/check_rulebook.py` passing for both Listening and `docs/rulebook/reading` (after `R-05` #211 merges).
  - *Current status:* Updated in PR #220 (`R-42`); unticked until #220 and #211 (`R-05`) merge on `dev`.
- [ ] **10. Rollback plan documented and verified on `dev`**
  - *Required:* [rollback.md](rollback.md) and [restore-database.md](restore-database.md) merged on `dev`, matching the `0004` downgrade guard in #213 (refusing downgrade while Reading rows exist and documenting `pg_restore` recovery).
  - *Current status:* Updated in PR #220 (`R-42`) to match merged #213; unticked until #220 merges on `dev`.

## Beta build verification (`make beta-up`)

Run on a host with Docker Compose and `.env` configured (including `make env-secrets` and at least one published Reading test in the local database):

```bash
make beta-up
curl -fsS http://localhost:8000/ready
curl -fsS http://localhost:3000/ > /dev/null
```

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
- **Module-aware Learner & Admin APIs:** Module/exam-type catalog filters, Reading attempts with `PassagePublic` payloads, post-submit `TextEvidence`, module-isolated progress and recommendations, and Reading admin review/publish enforcement (40 approved questions + 3 linked passages).
- **Operations & CI:** Updated deploy, rollback, restore, API regeneration, and validation runbooks plus CI Rule Book validation.

### Known issues / limitations (v1)
- Reading passage text cannot be edited in-place through the admin API (regenerate the passage instead).
- Diagram label completion images (`R-45`), passage highlight/notes (`R-36`), and optional practice per-passage timer (`R-46`) are stretch items outside v1.
- Band estimates are labelled **Estimated** (derived from published average raw-to-band tables) and are computed only for full 40-question attempts.
- *(Update before tagging with any remaining non-blocker items from the `R-43` bug bash and confirm `pillow` dependency audit status.)*

## PM handoff steps (for PM execution only)

Once every box above is checked on `dev`:

```bash
# Run by PM after final review on dev
git fetch origin
git checkout main && git pull --ff-only origin main
git merge --no-ff origin/dev -m "Release v0.2.0-reading"
git tag -a v0.2.0-reading -m "Release v0.2.0-reading: IELTS Reading module"
git push origin main --follow-tags
```
