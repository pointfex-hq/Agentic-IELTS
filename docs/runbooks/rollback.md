# Rollback

Record the failure and current image tags; stop writes if data integrity is uncertain. Confirm the previous application version supports the current database schema with the migration owner. Do not blindly downgrade migrations.

Set `API_IMAGE` and `WEB_IMAGE` to the recorded previous immutable tags. Using the same secured override as [deployment](deploy.md), run:

```bash
docker compose -f infra/compose.staging.yml -f "$DEPLOY_OVERRIDE" up -d --no-deps api web
curl -fsS http://localhost:8000/ready
```

Verify web, login, catalog and audio. If schema compatibility prevents rollback, coordinate a forward fix or approved [database restore](restore-database.md). A restore loses writes after the backup; record that loss window and obtain operator approval before switching traffic.
