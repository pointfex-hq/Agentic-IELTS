# Test lobby

**Purpose:** Choose a published Listening test and choose exam or practice mode.

```text
+------------------------------------------------+
| Listening tests             Progress | Account |
+------------------------------------------------+
| Search [________________]  Filters [v]         |
|                                                |
| Test card                                      |
| Title · 4 sections · 40 questions              |
| [Exam mode]                 [Practice mode]    |
|                                                |
| Test card ...                                 |
+------------------------------------------------+
```

**Elements:** catalog cards, search/filter controls, selected-test summary, mode description, start control, progress/account links.

**Primary action:** Select a test and start Exam or Practice.

**States:** empty: explain that no published tests are available; loading: non-interactive card placeholders; error: retry catalog request and retain filters; already-in-progress: offer Resume rather than create a duplicate attempt.

**Exam limits:** The mode description states that audio plays once per section, section order is fixed, and replay/pause/seek are unavailable. These are §4 rules.

**Accessibility:** Each card has an informative heading; mode controls are native buttons with mode-specific descriptions; keyboard focus follows search, filters, cards, then navigation.
