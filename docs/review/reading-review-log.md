# Reading review and publication log

[R-41 #200](https://github.com/pointfex-hq/Agentic-IELTS/issues/200) requires at least two Academic tests and one General Training test. Each needs 40 individual human approvals under [R-P5](../MASTER_CONTEXT_READING.md#r1-product-and-scope).

## Readiness

Review has not started. No live draft IDs, reviewer decisions, publications or learner results have been verified for this log.

| Check | Finding at dev commit `78e70ff` | Next check |
| --- | --- | --- |
| Complete passage access | [R-39 #198](https://github.com/pointfex-hq/Agentic-IELTS/issues/198) tracks missing uncited paragraphs. [PR #270](https://github.com/pointfex-hq/Agentic-IELTS/pull/270) supplies them. | Confirm that the deployed review tool shows every paragraph and heading in both views before assessing NOT GIVEN. |
| Live drafts | [R-40 #199](https://github.com/pointfex-hq/Agentic-IELTS/issues/199) has no verified live test IDs. The offline drafts were rolled back. | Match each ID in the [seed runbook](../runbooks/seed-library-reading.md) to an assembled draft with three linked passages and questions 1–40. Exclude single-section drafts. |

## Human review

Use one row per assembled test, including tests returned for regeneration. Record the reviewer and date for each decision range. Count only current approvals after edits. Keep answer keys, quotes and private reviewer notes out of this log.

| Test ID | Exam | Reviewer and date | Questions checked | Passages checked | Approved / 40 | Disposition and date |
| --- | --- | --- | --- | --- | --- | --- |

Apply the [generation rules](../rulebook/reading/generation.md) and [grading rules](../rulebook/reading/grading.md) to every question.

- Read all three passages for factual errors, awkward language, originality and offensive content. Include every short text in General Training.
- Check each answer slot for one defensible answer, natural wording, appropriate difficulty, valid answer forms and word limits. Verify the exact highlight and its evidence role. For NOT GIVEN, search the entire passage for the claim, its opposite and paraphrases. The anchor alone cannot prove absence.
- Approve individually. Reject with a reason or correct a small error and review the saved version again. Return drafts with extensive problems to role C. Publish only after confirming all 40 human approvals on that test ID. Use a new version for corrections after publication.

## Rejections, edits and recurring problems

Record a row per test and [primary rejection reason](reject_reasons.md). Count each rejection once, even if the question is later corrected. Record edits without rejection separately. Link recurring prompt problems to issues for role B and replacement drafts to their original test IDs.

| Test ID | Question numbers | Reason or edit | Reject count | Finding and fix | Follow-up issue or replacement ID |
| --- | --- | --- | --- | --- | --- |

## Learner verification

After publication, run each test once from the learner catalogue. Confirm the exam type and passage order, enter answers, submit, and compare results with feedback. Check that keys and evidence stay hidden until submission. Record any discrepancy with the affected question number and an issue link.

| Published test ID | Date | Start and answer | Submit | Result | Feedback | Findings |
| --- | --- | --- | --- | --- | --- | --- |
