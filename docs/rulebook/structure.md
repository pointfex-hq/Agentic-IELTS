# Rule Book: Test structure and delivery (R-STR)

These are product rules for the Agentic IELTS platform, not claims about the official test.
Normative sources: MASTER_CONTEXT §1, §4, §8. Where this file and MASTER_CONTEXT disagree, MASTER_CONTEXT wins.

Rules use **must** (checked by code or by the validator) and **should** (checked by reviewers).

## 1. Shape of a test

- **R-STR-01** A full test has exactly 4 sections and exactly 40 questions: 10 questions per section.
- **R-STR-02** Questions are numbered 1 to 40 in section order. Section *n* holds questions 10(n-1)+1 to 10n (Section 1 = Q1-10, Section 2 = Q11-20, Section 3 = Q21-30, Section 4 = Q31-40). Numbers are assigned at assembly (§9), not by the generator.
- **R-STR-03** Every question is worth exactly 1 mark, so the maximum raw score is 40. Marking is defined in grading.md (R-GRD-01).
- **R-STR-04** A section contains 1 to 4 question groups. Every group has exactly one question type, and its questions have consecutive numbers.
- **R-STR-05** Within a section, question numbers follow the order in which the answers are heard (see R-GEN-04 for the exceptions inside a group).
- **R-STR-06** A test becomes `published` only when all 40 questions are `approved` (§9). A published test is never edited; changes create a new test version (§5).

## 2. What each section sounds like

| Section | Speakers | Context | Typical content |
|---|---|---|---|
| 1 | exactly 2 | everyday, social or transactional | a booking, an enquiry, a registration; concrete facts such as names, dates, prices, addresses |
| 2 | exactly 1 | everyday, social | a guide, an announcement, an orientation talk about a place, service or event |
| 3 | 2 to 4 | education or training | students and/or a tutor discussing a project, a course or a placement; opinions and decisions |
| 4 | exactly 1 | academic | a lecture or talk on one academic topic with a clear structure |

- **R-STR-10** Section 1 is a dialogue between exactly 2 speakers in an everyday transactional situation. One speaker asks for or gives personal or practical details, the other records or supplies them.
- **R-STR-11** Section 2 is a monologue by exactly 1 speaker in an everyday social context (for example, a guide describing a site, or a manager introducing a new service).
- **R-STR-12** Section 3 is a conversation between 2 and 4 speakers in an education or training context. Speakers express opinions, agree, disagree and change their minds.
- **R-STR-13** Section 4 is a monologue by exactly 1 speaker on an academic subject, organised into clearly signposted parts (R-GEN-38).
- **R-STR-14** Speaker counts in R-STR-10 to R-STR-13 are checked by `check_script` (§9). A script with the wrong number of distinct speakers must be rejected.
- **R-STR-15** Within one test, the four sections should use different topics and at least two different accent profiles.
- **R-STR-16** Section difficulty should rise from Section 1 to Section 4: the median question difficulty (R-GEN-12) of a later section should not be lower than that of an earlier one.

## 3. Default blueprint

The blueprint is configurable in `apps/pipeline/seed/blueprint.yaml` (§4). It is a product default, not an official specification.

| Section | Question types (§4) | Default split |
|---|---|---|
| 1 | form, note or table completion; sentence completion | 6 + 4 |
| 2 | mcq_single; matching; map or plan labelling | 4 + 3 + 3 |
| 3 | mcq_single; mcq_multi; matching; sentence completion | 3 + 2 + 3 + 2 |
| 4 | note or summary completion; short answer; flow chart completion | 5 + 3 + 2 |

- **R-STR-20** Unless the blueprint file says otherwise, sections use the question types listed above for that section.
- **R-STR-21** The default split is a starting point. Any split is valid if it satisfies R-STR-01 and R-STR-04.
- **R-STR-22** `diagram_labelling` is not in the default blueprint but is a valid type. It may replace map or plan labelling in Section 2 or a completion group in Section 3 or 4.
- **R-STR-23** An `mcq_multi` group counts as `n_correct` questions (one question per correct option, §6).

## 4. Audio length targets

Targets are configurable per section in the blueprint. `check_script` converts a target duration into a word count at about 150 words per minute and accepts plus or minus 10% (§9).

| Section | Default target | Words at 150 wpm (+-10%) |
|---|---|---|
| 1 | 5 min 00 s | 750 (675-825) |
| 2 | 5 min 00 s | 750 (675-825) |
| 3 | 5 min 30 s | 825 (743-908) |
| 4 | 6 min 00 s | 900 (810-990) |

- **R-STR-30** A script must be within plus or minus 10% of the word count for its section's target duration.
- **R-STR-31** Target durations are read from configuration. Code must not hard-code the defaults above.
- **R-STR-32** Consecutive answers in the same section should be at least 10 seconds apart in the audio (measured between evidence start times), so a learner can write one answer before the next is heard.

## 5. Exam mode

- **R-STR-40** In exam mode each section's audio plays exactly once. Pause, seek, replay and speed change are not available.
- **R-STR-41** In exam mode sections are taken in order 1 to 4. A learner cannot go back to an earlier section's audio.
- **R-STR-42** After the last section's audio ends, a review window of `EXAM_REVIEW_SECONDS` (default 120) allows answer edits. What happens when the window closes is an open question (README).
- **R-STR-43** The server enforces R-STR-40 to R-STR-42 (§7, L-23). The UI only reflects what the server allows.
- **R-STR-44** The transcript and any answer, accepted answer or evidence are never shown before the attempt is submitted (§13).

## 6. Practice mode

- **R-STR-50** In practice mode the learner may pause and replay the audio and choose playback speed 0.75, 1 or 1.25.
- **R-STR-51** Practice attempts may cover a single section or any subset of sections.
- **R-STR-52** The transcript becomes available only after the attempt is submitted.

## 7. Results

- **R-STR-60** A band estimate is shown only for an attempt that includes all 4 sections (40 questions), and it is always labelled **Estimated**. The band table lives in MASTER_CONTEXT §8 and is not repeated here (see R-GRD-40).
- **R-STR-61** Partial attempts show the raw score and the accuracy percentage only.
