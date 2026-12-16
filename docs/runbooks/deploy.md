# Deploy

Use [MASTER_CONTEXT §13](../MASTER_CONTEXT.md) and [staging Compose](../../infra/compose.staging.yml). The staging workflow builds and smoke-tests images; remote rollout remains a platform TODO. Do not treat image publication as deployment.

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

The Compose database uses user `postgres` and database `listening`; URL-encode password characters in DATABASE_URL. Readiness requires connectivity and the Alembic revision at the shipped heads. Configure `STAGING_REGISTRY`, `STAGING_IMAGE_PREFIX`, `STAGING_REGISTRY_USER` and `STAGING_REGISTRY_TOKEN` for the image-publication workflow. Request logs include request IDs, timing and status. Local ports bind loopback; terminate TLS at ingress.
