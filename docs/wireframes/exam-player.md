# Exam player

**Purpose:** Present one fixed-order exam section while enforcing the exam audio rules.

```text
+------------------------------------------------+
| Test title | Section 2 of 4 | Questions 11–20 |
+------------------------------------------------+
| [Audio: Playing]  01:24 / 06:00                |
| Playback is available once for this section.    |
|                                                |
| [Question content area]                         |
| [Question navigator: 11 12 13 ... 20]          |
| [Save status]                 [Next question]  |
+------------------------------------------------+
```

**Elements:** section/order label, passive audio status, question content, question-number navigator, autosave status, next/previous question controls, review entry when final section permits it.

**Primary action:** Answer the current question and continue through the fixed section order.

**States:** loading: disable question controls until attempt and section data arrive; audio unavailable/error: explain and retry only the audio request; save pending/failed: announce save state and offer retry; review window: show remaining time and Submit for the final section.

**Exam limits:** Pause, seek, speed, replay, and an earlier section's audio are disabled. Audio is available once per section; section order is fixed; answer editing is available during the server-controlled final review window. All are §4 rules.

**Accessibility:** Audio status is text, not colour-only; disabled controls explain why; timer has a non-disruptive live announcement; navigator exposes question number and answer state.
