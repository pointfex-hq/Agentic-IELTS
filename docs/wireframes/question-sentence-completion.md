# Sentence completion

**Purpose:** Complete independent sentence prompts from the audio.

```text
1. The meeting begins at [____________].
2. Visitors should bring [____________].
```

**Elements:** instruction/word limit, sentence prompts, one labelled text input per question, shared player and navigation.

**Primary action:** Type a sentence-completion answer.

**States:** loading: prompt placeholders; empty: blank valid; autosave failure: retry indicator beside answer; server deadline: disable editing and explain why.

**Exam limits:** Exam-mode audio controls are disabled by §4; editing ends when the server-controlled review period ends (§4).

**Accessibility:** Numbered prompts label inputs; word limit is announced and visible; tab order follows question number.
