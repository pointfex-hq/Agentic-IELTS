# Table completion

**Purpose:** Fill cells in a data table from the audio.

```text
| Option | Cost | Available | 
| A      | [Q1] | [Q2]       |
```

**Elements:** instructions/word limit, column and row headers, numbered cell inputs, shared player and navigation.

**Primary action:** Enter text in the selected table cell.

**States:** loading: header-aware table placeholders; empty: blank cells allowed; autosave failed: retain typed value and retry; narrow layout: permit horizontal scroll without losing headers.

**Exam limits:** Shared player disables exam-incompatible playback controls (§4); cells remain answerable while allowed.

**Accessibility:** Use a semantic table with header associations; each input announces row, column, question number, and word limit.
