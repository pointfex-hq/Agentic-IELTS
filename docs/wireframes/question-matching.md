# Matching

**Purpose:** Match each numbered item to an option.

```text
Q1 Item one       [Choose A–E v]
Q2 Item two       [Choose A–E v]
Options: A ... B ... C ...
```

**Elements:** grouped instructions, numbered items, option list, one selection control per item, reuse rule message, shared player and navigation.

**Primary action:** Choose an option for each item.

**States:** loading: item/options placeholders; empty: each item is unselected; duplicate where reuse is disallowed: warn before save; autosave error: retain mappings and retry.

**Exam limits:** Shared player supplies §4 audio restrictions. When `allow_reuse` is false, explain that an option should be used once; this comes from §6.

**Accessibility:** Controls identify the item and selected option; options are available in text before controls; duplicate-use feedback identifies both affected question numbers.
