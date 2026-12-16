# Seed library review guide

Review each draft test as a learner first. A human reviewer listens to the
audio, checks the evidence, and decides whether to approve each question. The
full-stack and QA lead coordinates review. The audio and content owner resolves
generation and audio problems, and the frontend owner checks what learners see.

## Prepare the queue

Get the draft test IDs from the **Tests** table in `docs/reports/seed-library.md`,
which `listening-gen batch` writes (see the
[seed library runbook](../runbooks/seed-library.md#5-hand-off-to-reviewers-l-20)).
Use the report from the real generation run. A report that opens with a
**Fake dry run** banner, and any test titled `[FAKE] Listening Test N`, holds
placeholder content: never review or publish it.

Review only the assembled drafts titled `Listening Test N`. Before assembly the
pipeline also saves each section as its own draft, titled
`Generated Listening Section N: <topic>`. Approving those copies does not count
toward publishing a test, so leave them alone and always filter by test ID.

Open the internal Streamlit review tool using the [setup in the authoring guide](../authoring-guide.md#review-and-publish-available).
In the sidebar, enter the draft's UUID in **Test id (optional)** and use
**Status** to work through `validated` and `draft` questions. Select each item
from **Question** and check its **Validator report** before assigning a verdict.
Keep the private transcript, key, and evidence within the reviewer workspace.

Start with the [calibration exercise](#reviewer-calibration). Budget about one
minute for a straightforward question and two to three minutes for a question
that needs a replay or edit. Allow roughly 45–60 minutes per full test, with
extra time for audio issues or regeneration. Give each batch a named reviewer.

## Review a question

1. Read the learner-facing prompt, choices or template, and group instructions.
   Try to answer from the audio before opening the key. Use the evidence-window
   player to replay from about three seconds before the highlighted quote. Check
   that the quote is exact and its time range covers the answer.
2. Check that the audio supports one answer without outside knowledge. In choice
   groups, each distractor should be ruled out by what is said. For
   `mcq_multi`, check the exact set of correct letters and their slots.
3. Check the wording. The surrounding prompt should restate the audio and avoid
   copying eight or more consecutive words. A text answer must use words the
   listener hears and fit the prompt grammatically. Check answer order within
   the group and make sure one question does not reveal another.
4. Check accepted variants. Include the key and fair forms of the same answer
   supported by the audio, such as alternate date formats that fit the limit.
   The grader already handles case, supported UK/US spellings, and integers
   0–100 in words or digits. Check instruction wording and count words using
   [the marking rules](../rulebook/grading.md#3-word-limit).
5. Check the 1–5 difficulty tag against the [generation rules](../rulebook/generation.md).
   Use 1 for a direct answer with no distractor, 2 for light paraphrase, 3
   for clear paraphrase with a distractor, 4 for a corrected distractor or an
   answer spread across adjacent sentences, and 5 for the strongest paraphrase
   or several distractors. Apply the rules for that question type.

## Record a verdict

- **Approve** when the answer, evidence, instructions, variants, and difficulty
  satisfy the checks and the review tool accepts the schema and validation.
- **Edit, then recheck** for a small change supported by the same evidence, such
  as shortening a copied prompt or removing an unsupported variant. Save the edit
  and repeat the checks before approving.
- **Reject** when the recording omits the answer, supports multiple answers, or
  the fix needs new audio, evidence, or group design. Select an API reason in
  **Reject reason**, then click **Reject**. Record the question number, audio
  timestamp, and a short explanation in your review handoff. Use the
  [rejection reason reference](reject_reasons.md) to choose the closest code.
- **Flag audio** if the file is missing, clipped, out of sync, or unintelligible.
  Record the test ID, section, question numbers, playback timestamps, and what
  you heard. Hand the issue to the audio and content owner and leave affected
  questions pending until replacement audio and evidence have been checked.

## Check progress and publish

Run the read-only report with the review database configured in
`DATABASE_URL`.

```sh
uv run python apps/pipeline/scripts/review_stats.py --test-id <uuid> --test-id <uuid>
```

Repeat `--test-id` for each test from the report. Without it, the report lists
every test, including the per-section drafts. Pending includes both `draft` and
`validated` questions. Elapsed time from creation to last update includes time
in the queue and pipeline. Reviewer totals and active review time require
metadata beyond the timestamps currently stored.

Before publishing, confirm the test has four sections, ten questions per
section, and all 40 questions approved. Check the audio and any labelling assets.
Select any question from that test and click **Publish test**. Confirm the test
appears in the learner catalog. Create a new version for subsequent corrections.
Repeat for at least three complete tests and post the published test IDs, with
the `review_stats.py` output for them, on the L-20 issue.

## Reviewer calibration

These original examples use short transcript extracts. Decide whether to
approve, edit and recheck, or reject each item before opening the answer key.
Use the audio workflow above for actual questions.

| # | Audio extract | Draft item and stored answer |
| --- | --- | --- |
| 1 | “I’d like to pick up the kit on Thursday.” | Complete “Collection day ___”. ONE WORD ONLY. Key and accepted answer `Thursday`, difficulty 1. |
| 2 | “The lantern walk is on the fifteenth of June.” | “What is the date of the lantern walk?” NO MORE THAN TWO WORDS AND/OR A NUMBER. Key `15 June`, with `June 15`, `15th June`, and `June 15th` accepted, difficulty 2. |
| 3 | “The bus and the meeting room are both booked. We moved the visit because the lab benches are being replaced on Monday.” | “Why did they change the visit date?” A Bus cancelled, B Work in the lab, C Meeting room unavailable. Key B, difficulty 3. |
| 4 | “You can talk through projects in the glass room. The small loft is for reading alone.” | Match “Small loft” to A Work individually or B Discuss assignments. Key A, one use per letter, difficulty 3. |
| 5 | “The colour tells you how hard the plant is to look after.” | Complete “Plant care difficulty is shown by the ___”. ONE WORD ONLY. Key and accepted answer `colour`, difficulty 2. |
| 6 | “Your first session takes place in the Garden Room.” | Complete “Room for the first session ___”. ONE WORD ONLY. Key `Garden Room`, difficulty 1. |
| 7 | “We could meet Monday or Thursday. I’m waiting for Sam to choose.” | “Which day is confirmed for the meeting?” ONE WORD ONLY. Key `Thursday`, difficulty 3. |
| 8 | “The coach checks each student’s helmet before the trail opens.” | Complete “The coach checks each student’s helmet before the ___ opens.” ONE WORD ONLY. Key `trail`, difficulty 1. |
| 9 | “We supply pencils. Bring markers if you’d like to colour your map.” | Complete “Item supplied ___”. ONE WORD ONLY. Key `pencils`, accepted answers `pencils` and `markers`, difficulty 2. |
| 10 | “The Harbour Loop leaves from the museum every morning.” | “How far is the Harbour Loop?” NO MORE THAN TWO WORDS. Key `five kilometres`, difficulty 1. |

<details>
<summary>Expected verdicts</summary>

| # | Verdict | Reason |
| --- | --- | --- |
| 1 | Approve | Direct answer in the audio. The key fits the limit and the prompt. R-GEN-02, R-GEN-09. |
| 2 | Approve | Each accepted format represents the same spoken date and fits the stated limit. R-GEN-10. |
| 3 | Approve | Lab work is the reason for the change. The audio rules out the transport and venue distractors. R-GEN-06, R-GEN-11. |
| 4 | Approve | The loft is for individual work. The extra option fits the other room. R-GEN-141, R-GEN-142. |
| 5 | Approve | The answer is heard, the cue is paraphrased, and the grader accepts `color` automatically. R-GEN-07, R-GRD-22. |
| 6 | Reject | The two-word room name cannot fit the group limit. Send it back to fix the group instructions. R-GEN-09. |
| 7 | Reject | No day has been confirmed. The audio cannot establish one correct answer. R-GEN-02, R-GEN-06. |
| 8 | Edit and recheck | The prompt copies eight consecutive words. Rephrase the cue and retain the spoken key. R-GEN-03. |
| 9 | Edit and recheck | Remove `markers` from the accepted set. They are optional and the learner supplies them. R-GEN-10. |
| 10 | Reject | The recording gives the departure location and schedule. It never gives the distance. R-GEN-02, R-GEN-16. |

</details>
