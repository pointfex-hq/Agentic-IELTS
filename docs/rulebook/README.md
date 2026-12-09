# Listening Rule Book v1

The Rule Book turns the product rules in MASTER_CONTEXT (§1, §4, §6, §8, §9) into short, testable rules with stable IDs. Generation prompts (L-13, L-14, L-15), the validator (L-16), the grader (L-25) and reviewers cite these IDs.

All wording is original. It does not copy or paraphrase Cambridge or official IELTS materials, and it makes no claim about how the official test is built or marked.

| File | Rule IDs | Covers |
|---|---|---|
| [structure.md](structure.md) | `R-STR-nn` | 4 sections and 40 questions, what each section sounds like, speakers, default blueprint, audio length targets, exam and practice modes, results |
| [generation.md](generation.md) | `R-GEN-nn` | general item-writing rules, script-writing rules per section, one subsection per question type (13) |
| [grading.md](grading.md) | `R-GRD-nn` | marking conventions from §8 with worked examples |

## Rule IDs

- A rule is a bullet that starts with its bold ID, for example `- **R-GEN-12** ...`. Any other mention of an ID is a reference.
- IDs are stable. Never renumber or reuse an ID. To remove a rule, keep its line and replace the text with `(retired)`. New rules take the next free number in their block.
- Cite rules by ID in prompts, code comments, validator messages and PRs, for example `# R-GRD-24: plural mismatch scores 0`.
- `structure.md` defines only `R-STR` IDs, `generation.md` only `R-GEN` IDs, `grading.md` only `R-GRD` IDs.

## Checking the Rule Book

```bash
uv run python scripts/check_rulebook.py
```

The checker fails if:
- an ID is defined twice;
- an ID is defined in the wrong file;
- a referenced ID is not defined anywhere;
- a question type from `QuestionType` (§4) has no `### <type>` subsection in generation.md.

The same check runs in `make test` and CI (`scripts/tests/test_check_rulebook.py`).

## Changing the Rule Book

The Rule Book is a contract (§15). Changes need the `contract-change` label and review by the owners (B and E, see CODEOWNERS). If a rule disagrees with MASTER_CONTEXT, MASTER_CONTEXT wins: change MASTER_CONTEXT first (lead only), or record the problem under Open questions.

## Assumptions (v1)

These fill gaps in MASTER_CONTEXT with conservative product defaults. They can be changed by a normal Rule Book PR.

1. Speaker counts: Section 2 and Section 4 have exactly 1 speaker, Section 1 exactly 2, Section 3 between 2 and 4 (R-STR-10 to R-STR-13).
2. Audio length targets: 5:00, 5:00, 5:30 and 6:00 for Sections 1-4, configurable (R-STR-30, R-STR-31).
3. The default split of question types per section (R-STR-20, R-STR-21) is a suggestion; §4 only lists the types.
4. Answers in one section are at least 10 seconds apart (R-STR-32).
5. `mcq_single` has 3 options and one question per group (R-GEN-120); `mcq_multi` has 5 options (R-GEN-130).
6. `flow_chart_completion` and `summary_completion` are text-answer types with no list of options (R-GEN-80, R-GEN-90), because §4 puts them in the text-answer family.
7. Matching and labelling groups have more options than items (R-GEN-141, R-GEN-151, R-GEN-161, R-GEN-171).

## Open questions

These are places where §8 or §4 can be read in more than one way. The Rule Book does not decide them. The grader owner (E, L-25) and the MASTER_CONTEXT owners (A, B) should answer them, and the answer should go into §8 first.

1. **Number allowance in the word count (R-GRD-13).** With `allow_number` true, is exactly one digit token excluded from the count, or does the limit become `max_words + 1`? Does a number written in words ("fourteen") count as the number or as a word? Is a token with digits and symbols ("£7.50", "9:30", "14th") a number?
2. **Length in the near-miss rule (R-GRD-25).** Does "length >= 5" and "length >= 9" mean the length of the response, of the accepted answer, or of the longer of the two?
3. **Matching key reuse (R-GRD-32).** §8 says that with `allow_reuse` false only the first (lowest number) question using a repeated letter can earn a mark. Read literally, if that first question is wrong, a later question whose correct answer is that letter also scores 0. Is that intended, or should the mark go to the question whose key is that letter?
4. **Numbers 21-99 in words (R-GRD-21).** Should both "twenty-one" and "twenty one" be accepted? The hyphenated form counts as 1 word and the spaced form as 2 (R-GRD-12).
5. **Curly apostrophes (R-GRD-26).** NFKC does not turn `’` into `'`, so "children’s" typed on a phone would not match "children's". Should normalisation map typographic apostrophes and quotes to plain ones?
6. **Unanswered choice questions.** §8 defines `blank` only for text answers. Is an empty choice response `blank` (as in R-GRD-04) and how is an empty `mcq_multi` slot reported?
7. **End of the exam review window (R-STR-42).** Is the attempt submitted automatically when `EXAM_REVIEW_SECONDS` runs out, or are further edits simply rejected?
8. **Editing earlier sections in exam mode.** §4 forbids returning to an earlier section's audio. May the learner still change answers for an earlier section while a later section plays?
9. **Reading time.** Does the audio include pauses for reading the questions before each part, or does the UI give that time separately?
