# Listening beta session

The facilitator records the staging commit, approved test ID and device/browser matrix before inviting the team. Start once L-20 has approved the seed test and L-40 can display feedback. Use disposable learner accounts. Explain that the team will use aggregate completion, timing and accuracy to decide what to fix. Include an account in the export only with the participant’s consent. Keep the participant roster private.

| Minutes | Facilitator and participant actions |
|---|---|
| 0–10 | Confirm the build and audio output, explain data use and demonstrate filing a beta bug. Assign a second device or browser where available. |
| 10–55 | Everyone starts a full four-section exam, answers all question types, checks resume after refreshing, submits once and records completion. Check that exam audio cannot replay and answers survive refresh. |
| 55–80 | Backend owner checks autosave and deadlines. Audio owner checks clarity and section transitions. Frontend owner checks keyboard navigation, mobile layout and practice replay. AI owner and QA compare feedback quotes and timestamps with the approved transcript. Everyone opens progress after submission. |
| 80–100 | Ask participants which audio segment was hard to hear, which item felt unfair and why, whether a feedback tip was actionable, where the interface slowed them down and how the estimated band compared with expectations. Record the test and item numbers. |
| 100–120 | Group duplicates, assign owners, rerun fixes on the same test and record exit evidence below. |

Open the Beta bug form in GitHub with the build, device, exam or practice mode, section, steps, expected and observed result. Attach redacted screenshots. Exclude emails, signed audio links, tokens and raw learner responses.

| Severity | Decision and response target during the session |
|---|---|
| Blocker | Stops submission, loses answers or exposes private content. Stop the affected flow and assign immediately. Retest before exit. |
| Major | Wrong score or unusable primary flow with a workaround. Assign within 30 minutes and agree a fix date before exit. |
| Minor | Secondary feature or layout defect. Assign by end of session. |
| Polish | Cosmetic or copy issue. Record for the next backlog review. |

## Exit record

Record build, date, facilitator, participant completion count versus total, known issue links and owners, and the person who verified each fix. Exit requires every team member to have submitted a full exam and zero open blockers. Record incomplete runs explicitly.

## Aggregate export

Place consenting beta account UUIDs in a private text file, one per line. With PostgreSQL client tools installed and a read-only database connection configured through standard libpq environment variables, run:

    python apps/pipeline/scripts/export_beta_stats.py private-cohort.txt > beta-stats.csv

The export contains cohort totals and question UUIDs. It omits learner identifiers entirely. Completion is submitted attempts divided by started attempts. Mean seconds uses submitted attempts only. Accuracy uses graded answer rows; a question with no graded answers has no row. Keep small cohort reports within the team.
