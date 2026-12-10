# Results

**Purpose:** Show the submitted attempt's marks and route to feedback or next practice.

```text
+-----------------------------------------------+
| Results                                        |
| Score: 28 / 40     Estimated band: 6.5         |
| Section scores | Accuracy by question type     |
| [Review feedback]       [Progress] [Test list] |
+-----------------------------------------------+
```

**Elements:** raw score, full-test estimated band label, section scores, per-type accuracy, question-level graded rows, feedback/progress/catalog actions.

**Primary action:** Open feedback for a question or continue to Progress.

**States:** loading: score placeholders; partial attempt: show raw score and accuracy but no band; full-test raw score 0–10: show the label “Below Band 4 (no estimate)”; feedback pending: label feedback as preparing; error: retry result request.

**Exam limits:** None after submission. A band estimate is shown only for a four-section, 40-question attempt and is explicitly labelled Estimated; this is a §4 rule.

**Accessibility:** Score summaries are text and tables have headers; each question row states correct/incorrect and reason in text; do not rely on colour alone.
