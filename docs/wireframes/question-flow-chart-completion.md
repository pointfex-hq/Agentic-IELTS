# Flow-chart completion

**Purpose:** Fill missing steps in a sequential process.

```text
[Start] → [Q1: ______] → [Q2: ______] → [End]
```

**Elements:** instructions/word limit, ordered process steps, numbered blank inputs, shared player and navigation.

**Primary action:** Type the missing step for a selected flow node.

**States:** loading: ordered placeholders; empty: blanks remain valid; autosave error: retry; layout fallback: expose an ordered list when the diagram cannot fit.

**Exam limits:** Playback restrictions are supplied by the shared Exam player (§4); no answer key is exposed.

**Accessibility:** The visual flow has an equivalent ordered-list reading order; node inputs include step position, question number, and word limit.
