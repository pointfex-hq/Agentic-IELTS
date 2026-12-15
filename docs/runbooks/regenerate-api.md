# Regenerate OpenAPI and client

Start in the repository root with dependencies installed and environment exported as in [README](../../README.md).

```bash
make openapi
make gen-api
make schema
```

Review `docs/api/openapi.json`, `apps/web/src/lib/api/schema.ts` and `docs/schemas/` diffs. Run `make lint test` and repeat generation to check stability. Never hand-edit generated types. API/schema changes are contract changes: label the PR `contract-change`, identify affected consumers and request owner review under MASTER_CONTEXT §15. L-49 does not regenerate or change contracts.
