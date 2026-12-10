# Listening concurrency run

## Local integration run, 10 December 2026

Twenty concurrent exam-mode learners started the same published four-section fixture, started section one, and autosaved one answer every five seconds for five minutes. Each learner then requested submission. Load generator and service ran on the same machine over loopback HTTP. The API and autosave used real PostgreSQL transactions. The harness supplied disposable learner identities through the app's current_user_id dependency because L-21 is pending on dev.

Base dev 289e2d9 with L-46 at 03f18a9. Linux x86_64, Ryzen 5 5600, 12 logical CPUs, 7.7 GiB system RAM, Python 3.12, one Uvicorn process, PostgreSQL 16.2. Timing includes the client round trip. The p95 column uses the inclusive sample percentile. These figures describe the local run.

| Operation | Requests | HTTP status | Error rate | p50 ms | p95 ms |
|---|---:|---|---:|---:|---:|
| start | 20 | 200 | 0% | 95.44 | 106.05 |
| section | 20 | 200 | 0% | 72.62 | 91.83 |
| autosave | 1200 | 200 | 0% | 35.61 | 69.23 |
| submit | 20 | 501 | 100% | 6.21 | 11.23 |

The submit route in dev returns 501 until the L-28 handler lands. Submit latency here measures the stub response. Repeat against the real handler before accepting full exam throughput. The feedback regeneration limiter is owned by L-33. Login/register limits use the client IP, and submit limits use the authenticated learner. In this version those buckets are per API worker.

## Reproduce against integrated staging

Use a disposable local staging instance on port 8000, a published four-section test, and 20 learner accounts. Give each learner an editable question in section one. Put an array of 20 objects in a private JSON file with fields token, test_id and answer. The answer contains question_id and response. Run:

    k6 run -e FIXTURE=/absolute/path/cohort.json load/listening.js

Capture the commit, hardware, worker count, latency percentiles and failed checks. The autosave target is p95 under 300 ms. Once L-21 and L-28 are available, use real staging tokens and require all 20 submissions to succeed.
