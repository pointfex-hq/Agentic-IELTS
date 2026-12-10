# Listening wireframes

Text-only wireframes for human recreation and review in Figma. They document layout and behaviour only; they do not prescribe visual styling.

## Navigation map

```mermaid
flowchart TD
  A[Login / register] --> B[Test lobby]
  B -->|choose Exam| C[Exam player: section 1..4]
  B -->|choose Practice| D[Practice player: chosen section]
  C --> Q[Question screen]
  D --> Q
  Q -->|next / previous| Q
  C --> R[Review before submit]
  D --> R
  R --> S[Results]
  S --> F[Feedback]
  S --> P[Progress dashboard]
  F --> P
  P --> B
```

## Coverage checklist

- [ ] `login-register.md` — login and registration
- [ ] `test-lobby.md` — catalog and mode choice
- [ ] `exam-player.md` — each exam section
- [ ] `practice-player.md` — a chosen practice section
- [ ] `review-before-submit.md`
- [ ] `results.md`
- [ ] `feedback.md`
- [ ] `progress-dashboard.md`
- [ ] `question-form-completion.md`
- [ ] `question-note-completion.md`
- [ ] `question-table-completion.md`
- [ ] `question-flow-chart-completion.md`
- [ ] `question-summary-completion.md`
- [ ] `question-sentence-completion.md`
- [ ] `question-short-answer.md`
- [ ] `question-mcq-single.md`
- [ ] `question-mcq-multi.md`
- [ ] `question-matching.md`
- [ ] `question-map-labelling.md`
- [ ] `question-plan-labelling.md`
- [ ] `question-diagram-labelling.md`

## Assumptions

- These are content and interaction wireframes; all values come from the public attempt payload in Master Context §6 and §7.
- Feedback and transcripts are reachable only after submit (Master Context §§4, 6, 11, 13).
- Question components share the session shell described in `exam-player.md` or `practice-player.md`.
