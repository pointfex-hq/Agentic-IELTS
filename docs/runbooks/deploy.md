# Deploy

Use [MASTER_CONTEXT §13](../MASTER_CONTEXT.md) and [staging Compose](../../infra/compose.staging.yml). The staging workflow builds and smoke-tests images; remote rollout remains a platform TODO. Do not treat image publication as deployment. For a short team session on one computer, use the [shared beta build](../beta/README.md#shared-build) instead.

Record the release SHA and previous image tags. Back up PostgreSQL and audio storage. Build immutable API/web images from the reviewed commit and set `API_IMAGE`, `WEB_IMAGE`, `POSTGRES_PASSWORD` and `DATABASE_URL` securely. The database hostname inside Compose is `db`.

Before deployment, the operator must provide a deployment-specific Compose override: the checked-in file does not pass JWT/admin/audio secrets, persist local audio, or set web `API_BASE_URL` to the API container. Configure these, TLS ingress, explicit trusted proxy addresses and CORS origins before serving users. Do not put secrets in git.

With that reviewed override at a local path stored in `DEPLOY_OVERRIDE`:

```bash
docker compose -f infra/compose.staging.yml -f "$DEPLOY_OVERRIDE" up -d --wait db
docker compose -f infra/compose.staging.yml -f "$DEPLOY_OVERRIDE" run --rm migrate
docker compose -f infra/compose.staging.yml -f "$DEPLOY_OVERRIDE" up -d --no-deps api web
curl -fsS http://localhost:8000/ready
curl -fsS http://localhost:3000/ > /dev/null
```

Verify login, catalog and audio access via ingress before reopening traffic. Check logs without exposing credentials. If checks fail, stop rollout and use [rollback](rollback.md). Never run this against production merely to test documentation.

The Compose database uses user `postgres` and database `listening`; URL-encode password characters in DATABASE_URL. Readiness requires connectivity and the Alembic revision at the shipped heads. Request logs include request IDs, timing and status. Local ports bind loopback; terminate TLS at ingress.

## Published images

Every push to `main` runs the `Staging containers` workflow. Its `smoke` job builds the images and checks them with Compose. After that job passes, the `publish` job rebuilds the `api`, `pipeline` and `web` images and pushes each one tagged with the commit SHA. Only the `publish` job gets `packages: write`; pull-request runs keep a read-only token and never push.

By default no setting is needed. The images go to GitHub Container Registry, signed in with the workflow's built-in `GITHUB_TOKEN`:

```text
ghcr.io/pointfex-hq/agentic-ielts/<service>:<sha>
```

The workflow summary lists the pushed references. Each image carries the label `org.opencontainers.image.source`, so GHCR links the package to this repository. Use these references for `API_IMAGE` and `WEB_IMAGE`. A new GHCR package can start private. In that case either the account owner makes it public in the package settings, or the deploy host runs `docker login ghcr.io` with a token that has `read:packages`. If a push is refused with `denied` or 403, a package with that name probably exists without access for this repository: the account owner opens the package settings and gives this repository the Write role under Manage Actions access.

To publish to another registry, someone with admin access to the repository sets these under Settings > Secrets and variables > Actions:

| Kind | Name | Value |
| --- | --- | --- |
| Variable | `STAGING_REGISTRY` | Registry host, for example `registry.example.com` |
| Variable | `STAGING_IMAGE_PREFIX` | Image path in that registry, for example `team/listening` |
| Secret | `STAGING_REGISTRY_USER` | Registry user name |
| Secret | `STAGING_REGISTRY_TOKEN` | Registry token that can push |

Images then go to `$STAGING_REGISTRY/$STAGING_IMAGE_PREFIX/<service>:<sha>`. If `STAGING_REGISTRY` is set but the prefix or either secret is empty, the job fails before it builds anything and names the missing setting. `STAGING_IMAGE_PREFIX` alone is ignored, with a warning. Delete `STAGING_REGISTRY` to go back to GHCR.

## Reading module additions

See [MASTER_CONTEXT_READING.md](../MASTER_CONTEXT_READING.md) (§R4, §R6, §R12) for the Reading contract.

- **Migration `0004` (`0004_reading_module`):** Running `migrate` applies `0004`, which adds `tests.module` (default `'listening'`), `tests.exam_type`, the `passages` table, `sections.passage_id`, nullable `sections.audio_id`, `generation_runs.module`, and `module` on `user_type_stats` / `user_error_stats`. Existing Listening rows stay valid via defaults.
- **Environment variables (names only in `.env.example`):**
  - `READING_EXAM_SECONDS` — overall Reading exam timer in seconds (default `3600`).
  - `READING_GRACE_SECONDS` — post-deadline save grace window in seconds (default `10`).
  - `LLM_MODEL_VALIDATOR_ALT` — optional second model name for the Reading skeptic blind solver pass (empty disables the alternate model and reuses `LLM_MODEL_VALIDATOR`).
- **Content generation and review flow:** Reading generation is not available for real content yet: today only `uv run listening-gen reading section --exam-type academic --section 1 --fake` (a stub run) works. Once the Reading pipeline tasks (including R-23) are merged, `listening-gen reading section`, `reading assemble` and `reading batch` will follow the same dry-run, budget and human-review workflow as [Generate the seed library](seed-library.md). Reviewers inspect Reading items through `/api/v1/admin/questions?module=reading`; publishing a Reading test (`POST /api/v1/admin/tests/{id}/publish`) requires all 40 questions to be `approved` and all 3 passages linked.
- **Post-deploy verification:** In addition to Listening login, catalog, and audio checks, verify `GET /api/v1/tests?module=reading` returns published Reading tests without exposing passage text, answers, or evidence.
