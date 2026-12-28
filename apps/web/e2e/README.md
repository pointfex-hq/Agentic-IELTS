# Browser tests

Use a disposable local PostgreSQL database and the local audio store. Set
`DATABASE_URL` to that database and set `JWT_SECRET` and `AUDIO_URL_SECRET` for
the API process. Leave `LLM_PROVIDER` and `LLM_API_KEY` empty. The seed inserts
the same two published tests on each run. The Listening one contains one text
question and five seconds of silent audio per section. The Reading one is the
40-question Academic sample from `libs/core/tests/fixtures/reading`.

With the repository prerequisites installed, prepare the fixture:

```sh
make db-up db-migrate seed-e2e
```

On Windows with the existing PostgreSQL and Python setup, apply the migrations
and run `scripts/seed_e2e.py` with the checkout's Python. They must use the same
`DATABASE_URL` as the API.

Run `make dev-api` in one terminal. In another, run:

```sh
pnpm -C apps/web exec playwright install --only-shell chromium
pnpm -C apps/web build
pnpm -C apps/web exec playwright test
```

Playwright starts the production web server on port 3000. To use a web server
you already started, set `E2E_BASE_URL` to its origin. The web server uses
`API_BASE_URL` if the API listens on a different port.

The tests register disposable learners through the browser and start attempts
from the test catalog. The exam test plays each section and submits through the
session UI. The practice test checks real playback. The offline test disconnects
the browser and checks that an edit is saved after reconnecting.

`reading.pw.ts` takes the Reading sample as a full exam from the catalog to the
result and the feedback, with a reload in between. A second test leaves the exam
and comes back with the browser's Back button.

Failed cases retain a trace and screenshot under `var/playwright`. To inspect
a trace, run `pnpm -C apps/web exec playwright show-trace <path-to-trace.zip>`
with the trace path relative to `apps/web` or an absolute path.

`a11y.pw.ts` is different: it mocks the API in the browser, so it needs neither the API nor a
database. Run it alone with `pnpm -C apps/web exec playwright test a11y` after a build. See
`docs/a11y.md`.
