# Single-answer multiple choice

**Purpose:** Choose one option for one question.

```text
Q1. Which activity is included?
( ) A. Option text
( ) B. Option text
( ) C. Option text
```

**Elements:** stem, single-choice radio group, option keys/text, question number, shared player and navigation.

**Primary action:** Select exactly one option.

**States:** loading: radio placeholders; empty: no option selected; autosave pending/failed: announce selected value and retry; invalid content: no selection permitted and show error.

**Exam limits:** Shared player disables pause, seek, replay, and speed in exam mode (§4); changing a chosen option remains possible while answers are open.

**Accessibility:** Use a labelled `radiogroup`; each option has visible and announced key/text; arrow-key selection works.
