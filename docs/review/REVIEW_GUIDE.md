# Seed library review guide

For Reading, see [Review a Reading test](#review-a-reading-test). For Listening,
review each draft test as a learner first. A human reviewer listens to the
audio, checks the evidence, and decides whether to approve each question. The
full-stack and QA lead coordinates review. The audio and content owner resolves
generation and audio problems, and the frontend owner checks what learners see.

## Review a Reading test

1. [Start the tools](#start-the-tools) with the updated admin API and review app.
   In the sidebar choose **Module → Reading**. Match the test ID to the assembled
   draft in the [Reading run log](../runbooks/seed-library-reading.md#live-run-log).
   Skip single-section drafts. The assembled test has three passages and 40 questions.
2. Open **Whole test**. Read each passage in order, including every short text
   in General Training, its heading, all labelled paragraphs and any glossary.
   Check the wording for originality. If you see **Full passage unavailable**,
   choose **Reload this test**. If the warning persists, stop review and ask
   the API owner to check the deployed version and the section's passage link.
3. In **Review queue**, check flagged disagreements and ambiguous questions first.
   Compare the instructions, options, key, accepted answers and solver report
   with the highlighted quote and its evidence role. Confirm that exactly the
   intended answer is defensible. For **NOT GIVEN**, check every paragraph,
   including those no question cites. The highlighted anchor alone cannot
   establish that a claim is absent.
4. **Approve** a sound question or select a **Reject reason** and choose **Reject**.
   To correct an answer or evidence, use **Edit**. Enter one accepted answer per
   line and copy the exact quote from its labelled paragraph. **Save edits**
   clears the old validator report. Check the new highlight and review again.
5. At **40 / 40 approved**, verify the selected test ID and all three linked
   passages before choosing **Publish test**. Published questions are read-only.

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

## Start the tools

The review tool talks only to the admin API, so start the API first. Run both
from the repository root of the checkout (or with the same `AUDIO_STORE`) that
generated the library; otherwise the player has no audio. `.env` must set
`DATABASE_URL`, `ADMIN_API_KEY` and `AUDIO_URL_SECRET`. Ask the backend lead
for the admin key and never paste it in an issue or chat.

```sh
set -a && . ./.env && set +a
make dev-api                                # admin API on http://localhost:8000
```

In a second terminal:

```sh
set -a && . ./.env && set +a
export REVIEW_API_URL=http://localhost:8000
uv run streamlit run apps/review/app.py     # review tool on http://localhost:8501
```

See also the [authoring guide](../authoring-guide.md#review-and-publish-available).
In the sidebar, enter the draft's UUID in **Test id (optional)** and set
**Status** to `validated`. After each approval or rejection the page reloads
and opens the first question still in that status. Select an item from
**Question** at any time, and check its **Validator report** before assigning a
verdict. Keep the private transcript, key, and evidence within the reviewer
workspace.

Start with the [calibration exercise](#reviewer-calibration). Budget about one
minute for a straightforward question and two to three minutes for a question
that needs a replay or edit. Allow roughly 45–60 minutes per full test, with
extra time for audio issues or regeneration. Give each batch a named reviewer.

## Review a question

1. Read the learner-facing prompt, choices or template, and group instructions.
   The tool shows the instructions, the stored word limit, the template, and the
   distractor note. Try to answer from the audio before opening the key. Use
   the evidence-window player to replay from about three seconds before the
   highlighted quote. Check that the quote is exact and its time range covers
   the answer.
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
   or several distractors. Apply the rules for that question type. The tool
   cannot change the tag, and learners never see it. If it is wrong, note the
   question and the tag you expect in your handoff, but do not reject for the
   tag alone.

## Record a verdict

- **Approve** when the answer, evidence, instructions, variants, and difficulty
  satisfy the checks and the review tool accepts the schema and validation.
- **Edit, then recheck** for a small change supported by the same evidence, such
  as shortening a copied prompt or removing an unsupported variant. The tool can
  edit the prompt (JSON), the key, the accepted answers, and the group's options.
  It cannot edit the instructions, word limit, template, evidence, difficulty, or
  audio. Click **Save edits**, then repeat the checks on the reloaded question
  before approving. Editing a group's options sends the group's other questions
  back for review too.
- **Reject** when the recording omits the answer, supports multiple answers, or
  the fix needs new audio, evidence, or group design. Select an API reason in
  **Reject reason**, then click **Reject**. Record the question number, audio
  timestamp, and a short explanation in your review handoff. Use the
  [rejection reason reference](reject_reasons.md) to choose the closest code.
  A rejected question keeps its test from being published. Saving an edit sends
  it back to `validated` for another review. If no edit can fix it, hand it to
  the audio and content owner (see the
  [seed library runbook](../runbooks/seed-library.md#3-stop-resume-and-fix))
  and move on to another test.
- **Flag audio** if the file is missing, clipped, out of sync, or unintelligible.
  The tool has no flag button and no reason code for audio. Post the test ID,
  section, question numbers, playback timestamps, and what you heard as a
  comment on the L-20 issue for the audio and content owner. Do not approve or
  reject the affected questions: leave them pending until replacement audio and
  evidence have been checked.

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
section, and all 40 questions approved. The sidebar counter must read
`40/40 approved`. Check the audio and any labelling assets. The tool shows a
labelling group's image key but not the image. A key under `placeholders/`
means nobody has drawn the image yet, so learners would see no map or plan: do
not publish that test, and flag it to the audio and content owner like an
audio problem.

Select any question from that test and click **Publish test**. Sign in to the
learner web app and confirm the test appears on the **Tests** page (`/tests`).
A published test is read-only, and the tool refuses further edits. Report later
corrections to the content owner, who must make a new version of the test (no
tool does this yet). Repeat for at least three complete tests and post the
published test IDs, with the `review_stats.py` output for them, on the L-20
issue.

## When the tool refuses

| Message | Meaning | What to do |
| --- | --- | --- |
| `Set ADMIN_API_KEY before opening the review tool.` | The tool started without the admin key. | Load `.env` and restart the tool. |
| `Cannot reach the API at ...` | The admin API is not running at `REVIEW_API_URL`. | Start it with `make dev-api` and check the URL. |
| `API error: Invalid request parameters.` after **Approve** | The schema is invalid, the evidence quote is no longer in the transcript, the validator report failed, or the test is already published. | Read the validator report. Edit the question, or reject it with the closest reason. |
| `API error: Invalid request parameters.` after **Save edits** | The edit breaks the question schema or its group's rules, or the test is already published. | Fix the edit, or reject the question. |
| `API error: Invalid request parameters.` after **Publish test** | The test does not have exactly 40 questions, all approved. | Check the sidebar counter. Review the remaining questions. |

## Reviewer calibration

These original examples use short transcript extracts. Decide whether to
approve, edit and recheck, or reject each item before opening the answer key.
Use the audio workflow above for actual questions.

| # | Audio extract | Draft item and stored answer |
| --- | --- | --- |
| 1 | “I’d like to pick up the kit on Thursday.” | Complete “Collection day ___”. ONE WORD ONLY. Key and accepted answer `Thursday`, difficulty 1. |
| 2 | “The lantern walk is on the fifteenth of June.” | “What is the date of the lantern walk?” NO MORE THAN TWO WORDS AND/OR A NUMBER. Key `15 June`, accepted answers `15 June`, `June 15`, `15th June`, and `June 15th`, difficulty 2. |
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
| 2 | Approve | The accepted set includes the key. Each accepted format represents the same spoken date and fits the stated limit. R-GEN-10. |
| 3 | Approve | Lab work is the reason for the change. The audio rules out the transport and venue distractors. R-GEN-06, R-GEN-11. |
| 4 | Approve | The loft is for individual work. The extra option fits the other room. R-GEN-141, R-GEN-142. |
| 5 | Approve | The answer is heard, the cue is paraphrased, and the grader accepts `color` automatically. R-GEN-07, R-GRD-22. |
| 6 | Reject: `answer_violates_word_limit` | The two-word room name cannot fit the group limit. Send it back to fix the group instructions. R-GEN-09. |
| 7 | Reject: `ambiguous` | No day has been confirmed. The audio cannot establish one correct answer. R-GEN-02, R-GEN-06. |
| 8 | Edit and recheck | The prompt copies eight consecutive words. Rephrase the cue and retain the spoken key. R-GEN-03. |
| 9 | Edit and recheck | Remove `markers` from the accepted set. They are optional and the learner supplies them. R-GEN-10. |
| 10 | Reject: `evidence_not_found` | The recording gives the departure location and schedule. It never gives the distance. R-GEN-02, R-GEN-16. |

</details>
