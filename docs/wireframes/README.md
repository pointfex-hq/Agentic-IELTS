# Listening wireframes

Text-only wireframes for human recreation and review in Figma. They document layout and behaviour only; they do not prescribe visual styling.

## Navigation map

```mermaid
flowchart TD
  A[Login / register] --> B[Test lobby]
  B -->|resume in-progress attempt| C
  B -->|choose Exam| C[Exam player: section 1..4]
  B -->|choose Practice| D[Practice player: chosen section]
  C --> Q[Question screen]
  D --> Q
  Q -->|next / previous| Q
  C --> R[Review before submit]
  D --> R
  R --> S[Results]
  R -->|back to questions| Q
  S --> F[Feedback]
  S --> P[Progress dashboard]
  F --> P
  P --> B
```

## Coverage checklist

- [x] `login-register.md` — login and registration
- [x] `test-lobby.md` — catalog and mode choice
- [x] `exam-player.md` — each exam section
- [x] `practice-player.md` — a chosen practice section
- [x] `review-before-submit.md`
- [x] `results.md`
- [x] `feedback.md`
- [x] `progress-dashboard.md`
- [x] `question-form-completion.md`
- [x] `question-note-completion.md`
- [x] `question-table-completion.md`
- [x] `question-flow-chart-completion.md`
- [x] `question-summary-completion.md`
- [x] `question-sentence-completion.md`
- [x] `question-short-answer.md`
- [x] `question-mcq-single.md`
- [x] `question-mcq-multi.md`
- [x] `question-matching.md`
- [x] `question-map-labelling.md`
- [x] `question-plan-labelling.md`
- [x] `question-diagram-labelling.md`

## Assumptions

- These are content and interaction wireframes; all values come from the public attempt payload in Master Context §6 and §7.
- Feedback and transcripts are reachable only after submit (Master Context §§4, 6, 11, 13).
- Question components share the session shell described in `exam-player.md` or `practice-player.md`.
