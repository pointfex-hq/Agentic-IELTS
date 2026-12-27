# Rollback

Record the failure and current image tags; stop writes if data integrity is uncertain. Confirm the previous application version supports the current database schema with the migration owner. Do not blindly downgrade migrations.

Set `API_IMAGE` and `WEB_IMAGE` to the recorded previous immutable tags. Using the same secured override as [deployment](deploy.md), run:

```bash
docker compose -f infra/compose.staging.yml -f "$DEPLOY_OVERRIDE" up -d --no-deps api web
curl -fsS http://localhost:8000/ready
```

Verify web, login, catalog and audio. If schema compatibility prevents rollback, coordinate a forward fix or approved [database restore](restore-database.md). A restore loses writes after the backup; record that loss window and obtain operator approval before switching traffic.

## Reading module and migration `0004`

- **Code rollback without schema downgrade:** Roll back only `API_IMAGE` and `WEB_IMAGE` when the previous API image also ships migration `0004` as its head. A pre-`0004` API image cannot serve a `0004` database: `/ready` returns 503 because the revision differs from the image's head, and its progress writes fail because the two-column unique constraints on `user_type_stats` / `user_error_stats` are gone. To return to a pre-`0004` image, stop API writes and downgrade the schema first (next point).
- **Downgrading `0004` to `0003`:** Run the command below while `API_IMAGE` is still the current (`0004`) image, before switching tags; an older image does not contain revision `0004` and stops with `Can't locate revision`. Migration `0004` explicitly refuses to downgrade (raising an exception and rolling back) if **any** Reading rows exist (`tests.module = 'reading'`, `passages`, `sections.audio_id IS NULL` or `passage_id IS NOT NULL`, `generation_runs.module = 'reading'`, or `user_*_stats.module = 'reading'`). This prevents silent data loss or leaving behind 0-section Reading tests in the Listening catalog. Note also that PostgreSQL cannot drop enum values from `question_type` in place, so the 8 added Reading enum values stay safely unused after `downgrade 0003`.

  ```bash
  docker compose -f infra/compose.staging.yml -f "$DEPLOY_OVERRIDE" stop api
  docker compose -f infra/compose.staging.yml -f "$DEPLOY_OVERRIDE" run --rm migrate alembic -c apps/api/alembic.ini downgrade 0003
  ```

  From a repository checkout with `DATABASE_URL` exported, the same step is `uv run alembic -c apps/api/alembic.ini downgrade 0003`.

- If Reading traffic or seed tests have already been written and you must return to a pre-`0004` schema, take a fresh backup first and use [restore-database.md](restore-database.md) to recover a pre-`0004` snapshot rather than downgrading in place.
