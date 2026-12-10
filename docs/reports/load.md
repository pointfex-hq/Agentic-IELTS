# Listening concurrency run

Status: awaiting integrated exam API and a disposable local staging environment. No latency measurements are available yet.

Use a published four-section test and 20 disposable learner accounts. Supply a private JSON array of 20 objects with token, test_id and answer (question_id and response for an editable first-section question). Run `k6 run -e FIXTURE=/absolute/path/cohort.json load/listening.js`. The runner targets loopback and submits each attempt after five minutes. Capture the staging revision, PostgreSQL version, CPU and memory, autosave median and p95, error rate and failed check counts. The autosave target is p95 under 300 ms. Investigate failed starts before interpreting timing.
