# Reading bug bash

Task R-43 (#202). Everyone takes part, for about two hours. The [Listening beta guide](README.md) explains the shared build, the severity rules and what to keep out of a report.

**Status:** prepared, team session not held yet. Severities and decisions below are proposals until the team confirms them.

## Before the session

1. Merge #221 first. Without it, the beta build ignores `READING_EXAM_SECONDS`.
2. Use a database with one published Academic test and one published General Training test (#199, #200). For a trial run, `make seed-e2e` adds a short Academic sample to a local database. It has no General Training sample. Do not use it in a database you want to keep clean.
3. Run `make beta-up`, then `make beta-share` for the team address. Write down the commit (`git rev-parse --short HEAD`).
4. Give every scenario to at least one person. Include one phone and two different browsers.

## Scenarios

| # | Scenario | Do this | Expected |
|---|---|---|---|
| 1 | Academic full test | Take all 40 questions in exam mode and submit. | One 60-minute timer. Score out of 40 and an estimated Academic band. |
| 2 | General Training full test | The same with a General Training test. | Texts keep their headings. The band comes from the General Training table. |
| 3 | Practice one passage | Choose only Passage 2. | No timer. Raw score only, no band. |
| 4 | Timer reaches zero | Facilitator: restart the build with `READING_EXAM_SECONDS=120`. Keep typing until zero. | Answers lock and the attempt submits itself with the saved answers. |
| 5 | Reload | Answer five questions, wait for "Saved", reload. | Answers are kept. The timer does not restart. |
| 6 | Two tabs | Open one attempt in two tabs. Change the same answer in both, then submit. | Nobody is misled about which answer counts (see finding 3). |
| 7 | Offline for 30 seconds | Turn the network off, answer, wait 30 seconds, turn it on. | "Offline, retrying", then "Saved". The answer is kept. |
| 8 | Wrong and blank answers | Mix wrong, blank, misspelled and too long answers. | Each scores 0, with a fitting reason. |
| 9 | Every question type | Tick the types off across scenarios 1 and 2. | Every type can be answered by mouse and by keyboard. Diagram labels are not supported yet (#206). |
| 10 | Results and feedback | Open the explanation of three wrong answers. | The right sentence is highlighted in the passage and the explanation makes sense. |
| 11 | Progress and recommendations | Open Progress after submitting. | Reading scores, question types and Reading practice (see finding 2). |
| 12 | Listening still works | Take one Listening section and one full exam. | Audio, saving, score and feedback work as before. |

## Report a finding

Open one GitHub issue per finding with the build, device and browser, the steps, the expected result, the actual result and a severity. Check the table below first.

- **Blocker:** stops a submission, loses answers or exposes private content. Fixed before the release (R-44).
- **Major:** wrong or misleading result, or a main flow that needs a workaround. Fixed, or deferred with a written reason.
- **Minor:** anything else. Goes to the backlog.

The owner of the affected code fixes it in a small separate pull request.

## Findings

Found before the session on `dev` at `ff68ca9`, with the sample tests on a local build in Chromium, without an LLM.

| # | Finding | Severity | Proposed owner | Proposed decision | Ticket |
|---|---|---|---|---|---|
| 1 | Assembled Listening tests show "Missing question" in place of the gaps in notes. | Major | Content pipeline | Fix before the release. Check tests that are already assembled. | To file |
| 2 | Progress shows only Listening after a Reading attempt. | Major | Frontend | Fix before the release. | To file |
| 3 | Two tabs overwrite each other without a warning. The submitted tab can show a correct answer that is marked wrong. | Major | Frontend, Backend lead | Agree on the behaviour, then fix or defer. | To file |
| 4 | Saving answers has no rate limit, although §R12 says so. | Major | Backend lead | PM decides: add a limit or correct §R12. | To file |
| 5 | The API can stop responding under many simultaneous requests. Details go to the backend lead privately, because this repository is public. | Blocker | Backend lead | Fix before the release. | To file |
| 6 | The timer covers question buttons when the page is scrolled. | Minor | Frontend | Backlog | To file |
| 7 | Without an LLM, explanations of True/False mistakes are tagged "Other" and print `TRUE` and `FALSE`. | Minor | AI / LLM | Backlog | To file |
| 8 | The status says "Saved" for about 500 ms after an edit, before the save starts. | Minor | Frontend | Backlog | To file |
| 9 | Without an LLM, Reading recommendations give tips about audio and transcripts. | Minor | AI / LLM | Fix together with finding 2, which makes them visible. | To file |

### What was checked before the session

| Scenarios | Result |
|---|---|
| 1, 2, 3, 4, 5, 7, 8, 10 | Worked with the sample tests. Scenario 4 used a 40-second exam on a local API, not the beta build. |
| 6, 11 | Findings 2 and 3. |
| 9 | All types were displayed except diagram labels. Not every type was answered by keyboard. |
| 12 | The Listening browser tests passed. Finding 1 affects tests made by the pipeline. |

Not checked: the beta build itself, real generated tests, real phones, browsers other than Chromium, and explanations written by an LLM.

## Exit record

Fill in at the end of the session: build, date, facilitator, people who submitted a full test out of the total, open blockers, and who checked each fix. R-43 is done when every finding has a decision and every blocker has a fix pull request or a written decision.
