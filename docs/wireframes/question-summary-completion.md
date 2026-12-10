# Summary completion

**Purpose:** Complete a summary passage using information from the audio.

```text
The guide recommends [________] (Q1) before [________] (Q2).
```

**Elements:** summary text, inline numbered inputs, instructions/word limit, shared player and navigation.

**Primary action:** Type into the active summary blank.

**States:** loading: paragraph placeholders; empty: blank answer allowed; autosave error: preserve typed text; long text: maintain logical reading order when wrapped.

**Exam limits:** The shared Exam player disables playback controls per §4; transcript is not visible before submit (§4, §6).

**Accessibility:** Inputs have accessible labels built from nearby sentence context, question number, and word limit; do not encode blanks only with an underline.
