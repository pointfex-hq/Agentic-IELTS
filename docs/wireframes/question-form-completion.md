# Form completion

**Purpose:** Complete labelled fields in a form from the audio.

```text
FORM: Accommodation booking
Name: [____________]   Arrival date: [____________]
Questions 1–3 · [Previous] [Next]
```

**Elements:** group instructions, word-limit wording, form labels, one text field per question, question numbers, shared player and navigation.

**Primary action:** Enter a text answer in the selected blank.

**States:** loading: structured form placeholder; empty: blank inputs remain valid; autosave failed: mark the affected response and retry; malformed group: show recoverable content error.

**Exam limits:** Only the shared Exam player disables pause, seek, replay and speed (§4); form inputs remain editable while the server permits answers.

**Accessibility:** Labels bind to inputs; question number and word limit are in each accessible name; reading order follows the visual form.
