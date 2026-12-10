# Diagram labelling

**Purpose:** Assign labels to targets in a diagram.

```text
[Diagram image with targets 1, 2, 3]
1 [Choose A–F v]  2 [Choose A–F v]  3 [Choose A–F v]
```

**Elements:** diagram image, concise descriptive text, numbered target controls, option list, instructions, shared player and navigation.

**Primary action:** Select the option that labels each diagram target.

**States:** loading: diagram/controls placeholders; image unavailable: text target-list fallback; empty: unassigned targets; autosave error: retry without discarding selection.

**Exam limits:** Shared player controls are disabled according to §4 in exam mode; answer keys/evidence remain private before submit (§6).

**Accessibility:** Each target is operable without a pointer; diagram description conveys structure but not answers; current selection and target number are announced.
