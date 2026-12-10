# Review before submit

**Purpose:** Confirm answers before the learner submits an attempt.

```text
+-----------------------------------------------+
| Review answers                                |
| Answered 34 of 40 · Unanswered: 4, 18, ...    |
| [Question grid: answered / unanswered]        |
| [Back to questions]            [Submit]       |
+-----------------------------------------------+
```

**Elements:** answered count, unanswered question links, question grid, section summary, back-to-question action, submit action, confirmation message.

**Primary action:** Submit the completed attempt.

**States:** loading: summary placeholders; save pending: hold submit until the latest local answer has been saved; submit error: retain all selections and offer retry; submitted: navigate to Results without showing answer keys prematurely.

**Exam limits:** For exam mode this screen is available only in the final server-controlled review window; show its remaining time and prevent edits once the server rejects the deadline. This is a §4 rule.

**Accessibility:** Unanswered links include number and status; the grid uses buttons, not colour alone; the destructive/irreversible submit consequence is stated before the confirmation control.
