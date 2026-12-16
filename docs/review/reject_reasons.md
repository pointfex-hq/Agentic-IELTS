# Rejection reasons

Select one reason in the review tool's **Reject reason** menu. The tool sends
`{"reason": "<code>"}` to `POST /api/v1/admin/questions/{id}/reject`, using one
of the seven fixed [`AdminRejectReason`](../../apps/api/app/services/admin_questions.py)
values below. These values also match the validator's
[`RejectCode`](../../apps/pipeline/validation/rules.py).

| Admin API code | What it means | Example |
| --- | --- | --- |
| `solver_mismatch` | The independent solver gave a response that the grader marked wrong. | The audio says the gate opens at 9 a.m., while the key records 10 a.m. |
| `ambiguous` | The audio and item leave more than one plausible answer or leave the answer unsettled. | The recording offers Monday and Thursday, but neither is confirmed. |
| `evidence_not_found` | The evidence quote could not be located in the transcript. | The key cites “five kilometres”, but the recording only names the departure point. |
| `answer_violates_word_limit` | The text key exceeds the group’s word or number allowance. | “Garden Room” is the required response under ONE WORD ONLY. |
| `copies_transcript` | The prompt, options, or template copy at least eight consecutive transcript words. | The stem repeats “The coach checks each student’s helmet before the” verbatim. |
| `duplicate_answer_in_group` | Multiple slots in a group use the same answer where the group rules require distinct answers. | Two matching items both use C in a group that forbids reuse. |
| `option_balance` | Correct single-choice letters are heavily skewed within a section. | All four single-choice questions in a section have answer A. |

Record one primary reason where the review tool asks for one. Include the
question number and audio timestamp or evidence quote in your reviewer notes
so the content owner can reproduce the problem. The stats report ranks stored
rejections separately for each test.
