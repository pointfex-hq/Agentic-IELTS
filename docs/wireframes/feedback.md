# Feedback

**Purpose:** Explain submitted answers using the transcript and evidence.

```text
+-----------------------------------------------+
| Feedback | Question 14 of 40                   |
| Your answer | Correct answer | Result           |
| Why wrong | Where in audio | Tip | Error tag    |
| Transcript excerpt                            |
| [Previous] [Next]             [Back to results]|
+-----------------------------------------------+
```

**Elements:** question navigation, learner response, correct answer, reason code, `why_wrong`, `where_in_audio`, `tip`, `error_tag`, transcript excerpt, and result link. The error tag is displayed as text alongside the explanation.

**Primary action:** Move through feedback or return to Results.

**States:** pending: show a clear preparing status and polling/retry; unavailable/failed: show deterministic fallback feedback when supplied; loading/error: retain selected question and offer retry; no mistakes: celebrate completion and link to Progress.

**Exam limits:** Feedback, transcript, correct answers, accepted answers, and evidence are unavailable before submit. This is a §4 and §6 privacy rule.

**Accessibility:** Use semantic headings for feedback sections; transcript time references are plain text; question navigation announces the selected item; explanations are never conveyed by colour alone.
