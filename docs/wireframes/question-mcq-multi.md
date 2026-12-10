# Multiple-answer multiple choice

**Purpose:** Select the required number of distinct options for a group.

```text
Choose TWO letters.
[ ] A. Option text   [ ] B. Option text
[ ] C. Option text   [ ] D. Option text
Selected: 0 of 2
```

**Elements:** stem, required-selection count, checkbox options, selected count, question slots, shared player and navigation.

**Primary action:** Select the required number of options.

**States:** loading: checkbox placeholders; partial: show selection count; too many: prevent an additional choice and explain; autosave error: retain selection and retry.

**Exam limits:** Shared player applies §4 audio restrictions. The UI distributes selected letters into the group's question slots in sorted order, per §6.

**Accessibility:** A labelled checkbox group announces the required count and live selection count; do not use colour alone for selected state.
