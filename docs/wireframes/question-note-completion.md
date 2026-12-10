# Note completion

**Purpose:** Fill gaps in grouped notes from the audio.

```text
LECTURE NOTES
• Topic: [____________] (Q1)
• Key point: [________] (Q2)
```

**Elements:** title, note hierarchy, inline numbered blanks, instructions/word limit, shared player and navigation.

**Primary action:** Type the answer for the focused note blank.

**States:** loading: note-line placeholders; empty: blank answers allowed; autosave error: non-blocking retry; content error: show an accessible error region.

**Exam limits:** Audio restrictions come from the shared Exam player (§4); the note renderer has no answer hints.

**Accessibility:** Each input's label includes its surrounding note text, question number, and word limit; semantic lists preserve the notes hierarchy.
