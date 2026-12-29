# Reading load smoke test

## Local run, 29 December 2026

Twenty simulated learners sat the 40-question Academic fixture in exam mode, three rounds each. In every round each learner opened the catalog, started an attempt, read its state, autosaved one batch per passage (13, 13 and 14 answers) and submitted. A learner sends one request at a time, so at most 20 requests ran at once. There was no pause between requests, which is harsher than 20 real learners.

- **Result:** 0 errors in 420 requests. Submit was the only endpoint above 500 ms at p95.
- **Code:** `dev` at `7c9a9ff`.
- **Machine:** cloud container, Linux x86_64, Intel Xeon 2.60 GHz, 4 logical CPUs, 15 GiB RAM, Python 3.12.3.
- **Stack:** one Uvicorn process without reload, PostgreSQL 16.16 with default settings, no LLM provider. The load script, API and database shared the machine.

| Endpoint | Requests | Errors | p50 ms | p95 ms |
|---|---:|---:|---:|---:|
| `GET /tests?module=reading` | 60 | 0 | 145.5 | 193.8 |
| `POST /attempts` | 60 | 0 | 253.7 | 345.7 |
| `GET /attempts/{id}` | 60 | 0 | 223.7 | 295.9 |
| `PUT /attempts/{id}/answers` (batch) | 180 | 0 | 281.8 | 381.0 |
| `POST /attempts/{id}/submit` | 60 | 0 | 493.0 | **565.8** |

Times include the client round trip. Percentiles are inclusive sample percentiles of the successful requests.

## Above 500 ms at p95

`POST /attempts/{id}/submit`, at 565.8 ms. Two repeat runs on the same stack gave the same picture, also with 0 errors:

| p95 ms | Run 1 | Run 2 | Run 3 | One learner, 10 rounds |
|---|---:|---:|---:|---:|
| `GET /tests?module=reading` | 193.8 | 164.5 | 165.5 | 24.2 |
| `POST /attempts` | 345.7 | 323.6 | 322.3 | 33.6 |
| `GET /attempts/{id}` | 295.9 | 282.5 | 292.8 | 30.6 |
| `PUT /attempts/{id}/answers` (batch) | 381.0 | 352.6 | 304.9 | 39.5 |
| `POST /attempts/{id}/submit` | 565.8 | 542.0 | 522.0 | 67.4 |

With one learner, submit took 67.4 ms at p95. Most of the time under load is therefore probably waiting for the single API process, not marking. This was not profiled. Submit also starts a background feedback job in the same process, which adds work to the requests that follow.

Batch autosave had a p95 between 304.9 and 381.0 ms. That is above the 300 ms autosave target in the [Listening report](load.md), but the two runs are not comparable: that one saved one answer every five seconds on a faster machine.

## Reproduce

Use a disposable local database, because the script creates accounts and attempts. Never point it at a shared or production environment. It refuses any address that is not this machine.

    make db-up db-migrate seed-e2e
    LLM_PROVIDER= JWT_SECRET=local-load-test uv run uvicorn app.main:app --app-dir apps/api --no-proxy-headers --no-access-log --port 8000
    uv run python scripts/load_smoke_reading.py --users 20 --rounds 3

Run the last command in a second terminal. The make targets and the API need the same `DATABASE_URL` in their environment. Keep `LLM_PROVIDER` empty, because every submit starts a feedback job and a configured provider would be called.

The script takes about a minute, nearly all of it sign-up: the API allows 10 registrations and 10 logins a minute from one address, and the script waits when told to. Sign-up is not measured. The script prints the date, the machine and the table, and exits with status 1 if any request failed.

## Limits of this test

- One machine and one API process. These are not production figures.
- 60 requests per endpoint (180 for autosave), so p95 rests on a few slow requests.
- The fixture is one small published test. A larger catalog was not measured.
