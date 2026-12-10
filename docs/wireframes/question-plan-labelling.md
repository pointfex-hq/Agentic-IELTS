# Plan labelling

**Purpose:** Assign labels to locations on a plan image.

```text
[Plan image with targets 1, 2, 3]
1 [Choose A–F v]  2 [Choose A–F v]  3 [Choose A–F v]
```

**Elements:** plan image, orientation text, target list, option list, per-target controls, shared player and navigation.

**Primary action:** Choose a label for each plan target.

**States:** loading: placeholders; image error: accessible list fallback; empty: targets unselected; autosave failure: retained selections with retry.

**Exam limits:** The shared Exam player enforces §4 one-play/no-pause/no-seek/no-replay/no-speed behaviour; plan choices remain available until answers close.

**Accessibility:** Provide a non-visual target sequence and accessible control for each target; options and current values are read by assistive technology.
