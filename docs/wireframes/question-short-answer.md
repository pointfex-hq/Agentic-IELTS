# Short answer

**Purpose:** Answer direct prompts with short text from the audio.

```text
Q1. Where should visitors meet?
[________________________________]  NO MORE THAN TWO WORDS
```

**Elements:** direct prompt, instructions/word limit, text input, question number, shared player and navigation.

**Primary action:** Enter a concise text response.

**States:** loading: prompt placeholder; empty: blank response valid; autosave error: retain value and retry; word-limit reminder: informative only, never reveals correctness.

**Exam limits:** Shared player disables exam-incompatible playback (§4); no transcript or correct answer is shown before submit (§4, §6).

**Accessibility:** Prompt and word limit are programmatically associated with the input; errors and save status use live text.
