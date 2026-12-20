# Listening beta session

The facilitator records the staging commit, approved test ID and device/browser matrix before inviting the team. Start once L-20 has approved the seed test and L-40 can display feedback. Use disposable learner accounts. Explain that the team will use aggregate completion, timing and accuracy to decide what to fix. Include an account in the export only with the participant’s consent. Keep the participant roster private.

| Minutes | Facilitator and participant actions |
|---|---|
| 0–10 | Confirm the build and audio output, explain data use and demonstrate filing a beta bug. Assign a second device or browser where available. |
| 10–55 | Everyone starts a full four-section exam, answers all question types, checks resume by refreshing after a section’s audio has finished, submits once and records completion. Check that exam audio cannot replay and answers survive refresh. Do not refresh while exam audio plays: it plays once (R-STR-40), so the rest of that section is lost. |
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

## Known issues before the session

An automated pre-run on 18 December 2026 took a full 40-question exam with every question type on placeholder test data, then checked practice, feedback, progress, deadlines, keyboard use, a 375 px screen and the aggregate export. The browser suite was run again on 20 December with the fix below. No answer key was exposed before submission. The pre-run does not replace the team session: nobody has judged real audio, question fairness or the band estimate yet.

Do not file these again. Confirm the owners at the start of the session.

| Issue | Severity | Proposed owner |
|---|---|---|
| No real test exists yet. The seed library report is a fake dry run, because no TTS key is set. The session cannot start before L-20 has published a test. | Blocker | Audio and content owner |
| Section 2 of every generated test has four plan-labelling questions, but nothing draws the plan image, so learners cannot answer them. | Blocker | AI and content owners |
| Staging images are built, but nothing deploys them. The facilitator needs a build that everyone can reach. | Blocker | Platform owner |
| All learners share one limit of 10 sign-ins and 10 registrations a minute, because the web proxy does not pass on the learner’s address. With more than 10 people, stagger the sign-ins. | Minor | Backend owner |
| A signed exam audio link works again until it expires, so someone who copies it from the browser tools can replay the audio. | Minor | Backend owner |
| Answer fields stay enabled after the review window closes. A late change is refused with a message and is not saved. | Polish | Frontend owner |

Fixed after the pre-run: answers were lost when the 60-minute sign-in expired during an attempt. The page now renews the sign-in and saves them.

## Exit record

Record build, date, facilitator, participant completion count versus total, known issue links and owners, and the person who verified each fix. Exit requires every team member to have submitted a full exam and zero open blockers. Record incomplete runs explicitly.

## Aggregate export

Place consenting beta account UUIDs in a private text file, one per line. Point `DATABASE_URL` at a read-only database user (the script also opens a read-only transaction) and run:

    DATABASE_URL=... uv run python apps/pipeline/scripts/export_beta_stats.py private-cohort.txt > beta-stats.csv

The export contains cohort totals and question UUIDs. It omits learner identifiers entirely. Completion is submitted attempts divided by started attempts. Mean seconds uses submitted attempts only. Accuracy uses graded answer rows; a question with no graded answers has no row. Keep small cohort reports within the team.
