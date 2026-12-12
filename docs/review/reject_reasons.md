# Rejection reasons

<!-- # TODO(L-18): replace with the admin API's fixed list when merged -->

The current admin reject contract accepts a text field named `reject_reason`,
and the route is still pending L-18. When L-18 lands, use the exact reason
choices it exposes and update this reference to match.

These seven codes are the fixed L-16 validator findings from
[`RejectCode`](../../apps/pipeline/validation/rules.py). Use them to interpret
the validation report during review.

| Validator code | What it means | Example |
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
