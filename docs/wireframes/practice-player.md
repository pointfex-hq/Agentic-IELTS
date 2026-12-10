# Practice player

**Purpose:** Let a learner work through one selected section with practice playback controls.

```text
+------------------------------------------------+
| Practice | Section 3 | Questions 21–30         |
+------------------------------------------------+
| [Play/Pause] [Replay] [0.75x v] [seek bar]     |
|                                                |
| [Question content area]                         |
| [Question navigator] [Saved] [Next question]   |
+------------------------------------------------+
```

**Elements:** selected-section label, play/pause/replay controls, seek bar, speed selector (0.75/1/1.25), question content, navigator, autosave status, submit/review entry.

**Primary action:** Control audio as needed, answer questions, then review and submit.

**States:** loading: controls inactive while media metadata loads; no selected section: link back to the lobby; audio/save error: retry affordance with clear message; completed: show review action.

**Exam limits:** None of these playback controls are disabled in practice. Practice allows pause, replay, speed 0.75/1/1.25, and a single-section attempt; this distinction is a §4 rule.

**Accessibility:** Use labelled buttons and a keyboard-operable range input; announce playback rate and save state; maintain visible focus around all player controls.
