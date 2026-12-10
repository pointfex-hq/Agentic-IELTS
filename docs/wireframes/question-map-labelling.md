# Map labelling

**Purpose:** Assign option labels to marked locations on a map image.

```text
[Map image with labelled targets 1, 2, 3]
1 [Choose A–F v]  2 [Choose A–F v]  3 [Choose A–F v]
Options: A ... B ... C ...
```

**Elements:** image, text alternative, numbered target list, option list, selection controls, shared player and navigation.

**Primary action:** Assign a label to each map target.

**States:** loading: image and target placeholders; image error: preserve a text alternative/target list; empty: targets unassigned; autosave error: retain choices and retry.

**Exam limits:** Shared player disables pause, seek, replay, and speed in exam mode (§4); image labels and options do not expose answers (§6).

**Accessibility:** Every target has a text equivalent and keyboard control; image alt text explains orientation without encoding answer data; never require clicking image coordinates.
