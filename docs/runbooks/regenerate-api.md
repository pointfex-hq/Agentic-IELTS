# Regenerate OpenAPI and client

Start in the repository root with dependencies installed and environment exported as in [README](../../README.md).

```bash
make openapi
make gen-api
make schema
```

Review `docs/api/openapi.json`, `apps/web/src/lib/api/schema.ts` and `docs/schemas/` diffs. Run `make lint test` and repeat generation to check stability. Never hand-edit generated types. API/schema changes are contract changes: label the PR `contract-change`, identify affected consumers and request owner review under MASTER_CONTEXT §15.

## Reading module notes

- Any Reading change to `apps/api/app/schemas/http.py`, routers, or `libs/core/listening_core/schemas/` (`QuestionType`, `TextEvidence`, `Passage`, `PassagePublic`, `ReadingExplanation`) changes the generated contract artifacts. Run all three commands above (`make openapi`, `make gen-api`, `make schema`) as applicable and commit the regenerated files.
- **After rebasing across stacked or contract PRs (§R14):** Never hand-merge `docs/api/openapi.json`, `docs/schemas/*.json`, or `apps/web/src/lib/api/schema.ts`. Resolve conflicts by taking either side, then re-run `make openapi`, `make schema`, and `make gen-api` and commit the clean output.
- Verify `apps/api/tests/test_contract.py` passes (it checks that `docs/api/openapi.json` matches the running FastAPI app and that pre-submit responses exclude private fields).
