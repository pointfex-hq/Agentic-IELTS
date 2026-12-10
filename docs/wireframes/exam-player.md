# Exam player

**Purpose:** Present one fixed-order exam section while enforcing the exam audio rules.

```text
+------------------------------------------------+
| Test title | Section 2 of 4 | Questions 11–20 |
+------------------------------------------------+
| [Start section 2] [Time remaining: 05:06]      |
| [Audio: Playing]  01:24 / 06:00                |
| Playback is available once for this section.    |
|                                                |
| [Question content area]                         |
| [Question navigator: 11 12 13 ... 20]          |
| [Save status]                 [Next question]  |
+------------------------------------------------+
```

**Elements:** section/order label, explicit **Start section N** action, passive audio status, server-derived section time-remaining indicator, question content, question-number navigator, autosave status, next/previous question controls, review entry when final section permits it.

**Primary action:** Start the current section, then answer the current question and continue through the fixed section order. Starting a section starts its server clock; sections must be started in order.

**States:** loading: disable question controls until attempt and section data arrive; audio loading/network failure before a URL is issued: explain the failure and allow one request; issued URL: retain and reuse the already-issued signed URL until it expires, without requesting a new one; `403 audio_already_played`: show “Audio already played / section time over”, explain the exam rule, and provide no retry button; `409 section_not_started`: explain that the learner must start this section in order; save pending/failed: announce save state and offer retry; `409 answer_not_editable`: tell the learner answers are locked, disable answer inputs, and allow review and Submit only; review window: show remaining time and Submit for the final section.

**Exam limits:** Pause, seek, speed, replay, and an earlier section's audio are disabled. Audio is available once per section; section order is fixed. Each section has a server-set deadline of audio duration plus 30 seconds' grace, displayed as the section timer. After the last section deadline, the server opens the final review window for `EXAM_REVIEW_SECONDS` (default 120 seconds); answer editing is available only while the server allows it. All are §4 rules.

**Accessibility:** Audio status is text, not colour-only; disabled controls explain why; timer has a non-disruptive live announcement; navigator exposes question number and answer state.
