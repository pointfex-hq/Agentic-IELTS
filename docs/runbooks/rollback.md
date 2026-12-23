# Rollback

Record the failure and current image tags; stop writes if data integrity is uncertain. Confirm the previous application version supports the current database schema with the migration owner. Do not blindly downgrade migrations.

Set `API_IMAGE` and `WEB_IMAGE` to the recorded previous immutable tags. Using the same secured override as [deployment](deploy.md), run:

```bash
docker compose -f infra/compose.staging.yml -f "$DEPLOY_OVERRIDE" up -d --no-deps api web
curl -fsS http://localhost:8000/ready
```

Verify web, login, catalog and audio. If schema compatibility prevents rollback, coordinate a forward fix or approved [database restore](restore-database.md). A restore loses writes after the backup; record that loss window and obtain operator approval before switching traffic.

## Reading module and migration `0004`

- **Code rollback without schema downgrade:** Prefer rolling back only `API_IMAGE` and `WEB_IMAGE` when possible. Migration `0004` preserves Listening defaults (`tests.module = 'listening'`, `user_*_stats.module = 'listening'`), except pre-`0004` API builds expect the older two-column unique constraints on `user_type_stats` / `user_error_stats` (`ON CONFLICT (user_id, question_type)`). Verify compatibility with the backend owner before serving writes on a pre-`0004` API against a `0004` database.
- **Downgrading `0004` (`alembic -c apps/api/alembic.ini downgrade 0003`):** Migration `0004` explicitly refuses to downgrade (raising an exception and rolling back) if **any** Reading rows exist (`tests.module = 'reading'`, `passages`, `sections.audio_id IS NULL` or `passage_id IS NOT NULL`, `generation_runs.module = 'reading'`, or `user_*_stats.module = 'reading'`). This prevents silent data loss or leaving behind 0-section Reading tests in the Listening catalog. Note also that PostgreSQL cannot drop enum values from `question_type` in place, so the 8 added Reading enum values stay safely unused after `downgrade 0003`.
- If Reading traffic or seed tests have already been written and you must return to a pre-`0004` schema, take a fresh backup first and use [restore-database.md](restore-database.md) to recover a pre-`0004` snapshot rather than downgrading in place.
