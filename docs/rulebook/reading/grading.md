# Reading marking and scoring

[Reading master context](../../MASTER_CONTEXT_READING.md) §§R2, R7 and R10 defines the Reading overrides. [Platform master context §8](../../MASTER_CONTEXT.md#8-grading-and-scoring-specification) defines shared text-answer matching and choice behaviour.

## Marks and typed responses

- **RD-GRD-01** Deterministic code awards one mark per correct question or slot and zero for an incorrect or blank response. Add marks without penalties. LLM explanations and tags do not affect marks.
- **RD-GRD-02** Use shared §8 for normalisation, word counting, number allowances and matching against accepted answers. Check the word limit first. An over-limit response scores zero even when its text matches a key.
- **RD-GRD-03** Use the shared spelling and number rules in §8, including listed UK/US pairs and integers 0–100 in words or digits where the response fits the limit. Text keys and valid variants are authored under RD-GEN-08. Near-miss spelling and singular/plural mismatches score zero and can inform feedback.
- **RD-GRD-04** Grade the typed completion types, short answers and diagram labels with the shared text grader. Use the choice grader for a summary word bank.

## Choice keys and reuse

- **RD-GRD-05** Match the selected option key case-insensitively against the group's keys. An empty response is `blank`. A nonempty value outside the options is `invalid_option`. A valid key that differs from the answer scores zero.
- **RD-GRD-06** Accept the exact keys `TRUE`, `FALSE`, `NOT_GIVEN` for factual statements and `YES`, `NO`, `NOT_GIVEN` for writer-view claims, subject to case normalisation. For example, a FALSE response to a NOT GIVEN item scores zero under RD-GEN-12.
- **RD-GRD-07** Grade `mcq_multi` as a set over its question slots. Award one mark for each distinct correct choice. Selection order and repeated choices do not change the total.
- **RD-GRD-08** When `allow_reuse=false`, accept repeats as input for matching and summary word bank groups. Among the items that share a key, only the lowest-numbered one can earn a mark, and only if that key is its correct answer. A valid key chosen wrongly for an earlier item is used up, so a later item with the same key scores zero. Blank and invalid responses use up no key. This is the Listening `matching` rule, as §R2 requires. When reuse is allowed, score each item independently.

## Scores, bands and feedback

- **RD-GRD-09** Compute the raw score by summing marks, section scores over sections 1–3, and accuracy for each attempted question type. Partial attempts have raw scores and accuracy only.
- **RD-GRD-10** Estimate a band only when the attempt includes all 40 questions. Use the table for the test's exam type in §R2. Label the result **Estimated**.
- **RD-GRD-11** For a full attempt below the lowest row of its exam-type table, return a null band and show the label `Below Band <lowest band in the table> (no estimate)`.
- **RD-GRD-12** Under §R10, tag a wrong TRUE/FALSE or YES/NO choice against NOT GIVEN, or the reverse, as `tfng_confusion`. The marking results `spelling_near_miss`, `plural_mismatch`, `exceeds_word_limit` and `blank` give the tags `spelling`, `plural`, `word_limit` and `blank`. For any other wrong answer the LLM chooses `distractor_trap`, `paraphrase_miss`, `main_idea_miss` or `other`. Reading does not use the Listening tags `number_confusion` and `missed_signpost`. Explanations cite the Reading text evidence. Release evidence and explanations after submit as in RD-STR-11.
