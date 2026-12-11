# Rule Book: Marking conventions (R-GRD)

Implemented by the grader in `libs/core/listening_core/grading/` (L-25) and used by the validator (L-16) and the feedback tagger (§11).
Normative source: **MASTER_CONTEXT §8**. This file explains §8 with worked examples. It adds no new marking behaviour; if it ever seems to, §8 wins and the difference is an open question in README.md.

In the examples, "Key" is `correct_answer`, "Accepted" is `accepted_answers`, and "Result" gives the reason code (§6 `ReasonCode`) and the mark.

## 1. Marks

- **R-GRD-01** Each question is worth 1 mark. A correct answer earns 1, anything else earns 0. There are no partial marks.

| Situation | Result |
|---|---|
| Correct answer to Q7 | `correct`, 1 |
| Answer half right, e.g. key "garden gloves", response "garden" | `wrong`, 0 (no half marks) |
| 31 correct answers in a full test | raw score 31 of 40 |

- **R-GRD-02** There is no negative marking. A wrong or blank answer scores 0 and never reduces the score of other questions.

| Situation | Result |
|---|---|
| 30 correct, 6 wrong, 4 blank | raw score 30 (not 24) |
| Learner guesses every unknown MCQ | guesses that are wrong score 0, not -1 |

- **R-GRD-03** Marking is deterministic code. The same question and response always give the same result. No LLM is called during marking (P1). `spelling_near_miss` and `plural_mismatch` exist only to tag mistakes for feedback; they always score 0.

| Situation | Result |
|---|---|
| Same attempt graded twice | identical reason codes and marks |
| Response "Pemberten", key "Pemberton" | `spelling_near_miss`, 0, never upgraded to 1 by any model |

- **R-GRD-04** A blank answer scores 0. A text response is blank if it is empty after normalisation (R-GRD-10). A choice response is blank if it is missing or empty; `{"choice": ""}` is how a learner clears a choice (MASTER_CONTEXT §6).

| Response | Result |
|---|---|
| `""` | `blank`, 0 |
| `"   "` | `blank`, 0 |
| `"."` (only punctuation, stripped by R-GRD-11) | `blank`, 0 |
| choice `""` (cleared) | `blank`, 0 |

## 2. Normalisation (text answers)

- **R-GRD-10** Before comparing, the response and every accepted answer are normalised: Unicode NFKC, trim, collapse runs of whitespace to one space, casefold. Capitalisation is therefore ignored.

| Key | Response | Result |
|---|---|---|
| Greenwood | `greenwood` | `correct`, 1 |
| Greenwood | `GREENWOOD` | `correct`, 1 |
| garden gloves | `  Garden    Gloves ` | `correct`, 1 |

- **R-GRD-11** Normalisation strips the characters `. , ; : ! ?` from the start and end only. Hyphens, apostrophes and all other characters inside the answer are kept and must match.

| Key / Accepted | Response | Result |
|---|---|---|
| Greenwood | `Greenwood.` | `correct`, 1 |
| £7.50 / [£7.50, 7.50] | `7.50` | `correct`, 1 (listed form) |
| £7.50 / [£7.50] | `7.50 pounds` | `wrong`, 0 (form not listed, see R-GEN-10) |

## 3. Word limit

- **R-GRD-12** Words are counted by splitting on whitespace. A hyphenated compound counts as 1 word. Each number written in digits counts as 1 word.

| Response | Count |
|---|---|
| `garden gloves` | 2 words |
| `part-time` | 1 word |
| `14 March` | 2 words (1 number + 1 word) |

- **R-GRD-13** If the count is greater than `max_words`, the result is `exceeds_word_limit` and 0 marks, even if the correct words are inside the response. When `allow_number` is true, the limit also allows a number; when it is false, a number counts like any other word. (How exactly the number allowance is counted is an open question in README.md; the examples below give the same result under any reading of §8.)

| Limit | Response | Result |
|---|---|---|
| NO MORE THAN TWO WORDS | `some garden gloves` (key "garden gloves") | `exceeds_word_limit`, 0 |
| ONE WORD ONLY | `14 March` | `exceeds_word_limit`, 0 (no number allowance) |
| ONE WORD AND/OR A NUMBER | `14 March` | within the limit, then compared as usual |

- **R-GRD-14** The word limit is checked before the response is compared with the accepted answers (step 2 before step 3 in §8).

| Limit | Key / Accepted | Response | Result |
|---|---|---|---|
| ONE WORD ONLY | part-time / [part-time] | `part time` | `exceeds_word_limit`, 0 (2 words, so it is never compared) |
| ONE WORD ONLY | museum / [museum] | `the museum` | `exceeds_word_limit`, 0 |
| NO MORE THAN TWO WORDS | museum / [museum, the museum] | `the museum` | `correct`, 1 |

## 4. Matching text answers

- **R-GRD-20** A text response is correct only if its normalised form equals one item of the accepted set. The accepted set is every item of `accepted_answers`, normalised, plus the automatic expansions in R-GRD-21 and R-GRD-22. Nothing else is accepted: no stemming, no synonyms, no fuzzy matching for marks.

| Accepted | Response | Result |
|---|---|---|
| [14 March, March 14, 14th March] | `march 14` | `correct`, 1 |
| [14 March, March 14] | `14/03` | `wrong`, 0 (format not listed) |
| [glossary] | `word list` | `wrong`, 0 (synonym, not accepted) |

- **R-GRD-21** Whole numbers from 0 to 100 are accepted automatically as digits or as words, in both directions. Other numbers, decimals, prices, times, dates and ordinals are accepted only in the forms listed in `accepted_answers`.

| Accepted | Response | Result |
|---|---|---|
| [twenty] | `20` | `correct`, 1 |
| [7] | `seven` | `correct`, 1 |
| [150] | `one hundred and fifty` | `wrong`, 0 unless that form is listed (and it must also fit the word limit) |

- **R-GRD-22** UK and US spellings are both accepted for word pairs listed in `uk_us.json`, in both directions. Pairs that are not in the file are accepted only if listed in `accepted_answers`.

| Accepted | Response | Result |
|---|---|---|
| [colour] | `color` | `correct`, 1 (pair in `uk_us.json`) |
| [theater] | `theatre` | `correct`, 1 (pair in `uk_us.json`) |
| [centre] | `center` | `correct`, 1 if the pair is in the file; otherwise it is marked as in R-GRD-25 |

- **R-GRD-23** Hyphenation must match an accepted form. A hyphenated and an unhyphenated spelling are both correct only if both are listed (and both fit the limit, R-GRD-14).

| Limit | Accepted | Response | Result |
|---|---|---|---|
| NO MORE THAN TWO WORDS | [part-time, part time] | `part time` | `correct`, 1 |
| NO MORE THAN TWO WORDS | [part-time] | `part time` | `spelling_near_miss`, 0 (one character different) |
| NO MORE THAN TWO WORDS | [part-time] | `parttime` | `spelling_near_miss`, 0 |

- **R-GRD-24** A response that matches an accepted answer except for a plural or singular ending (`s` or `es`) is `plural_mismatch` and scores 0. If both forms are acceptable, both must be listed.

| Accepted | Response | Result |
|---|---|---|
| [gloves] | `glove` | `plural_mismatch`, 0 |
| [box] | `boxes` | `plural_mismatch`, 0 |
| [Thursday, Thursdays] | `thursdays` | `correct`, 1 |

- **R-GRD-25** Spelling must be exactly right. A response within a small edit distance (Damerau-Levenshtein) of an accepted answer is tagged `spelling_near_miss` and scores 0: distance 1 or less for words of 5 or more characters, distance 2 or less for 9 or more characters. Shorter or more distant responses are `wrong`.

| Accepted | Response | Result |
|---|---|---|
| [Pemberton] | `Pemberten` | `spelling_near_miss`, 0 (distance 1) |
| [accommodation] | `accomodaton` | `spelling_near_miss`, 0 (distance 2, long word) |
| [glossary] | `glosery` | `wrong`, 0 (distance 2, word shorter than 9) |

- **R-GRD-26** Apostrophes are kept by normalisation, so a missing or extra apostrophe is a spelling difference.

| Accepted | Response | Result |
|---|---|---|
| [children's] | `childrens` | `spelling_near_miss`, 0 |
| [St Ann's] | `st ann's` | `correct`, 1 |
| [its] | `it's` | `wrong`, 0 (word shorter than 5 characters, so not a near miss) |

- **R-GRD-27** The text-answer checks run in this fixed order, and the first one that applies decides the result: blank (R-GRD-04), word limit (R-GRD-13), accepted set (R-GRD-20), plural (R-GRD-24), near miss (R-GRD-25), otherwise `wrong`.

| Limit | Accepted | Response | Result |
|---|---|---|---|
| ONE WORD ONLY | [gloves] | `garden glove` | `exceeds_word_limit`, 0 (limit is checked before plural) |
| NO MORE THAN TWO WORDS | [gloves] | `glove` | `plural_mismatch`, 0 (plural is checked before near miss) |
| NO MORE THAN TWO WORDS | [child] | `children` | `wrong`, 0 (not an s/es plural, distance 3) |

## 5. Choice answers

- **R-GRD-30** A choice response is converted to upper case and compared with the option keys of the group. A key that is not one of the group's options is `invalid_option` and scores 0.

| Options | Key | Response | Result |
|---|---|---|---|
| A, B, C | B | `b` | `correct`, 1 |
| A, B, C | B | `A` | `wrong`, 0 |
| A, B, C, D, E | C | `F` | `invalid_option`, 0 |

- **R-GRD-31** An `mcq_multi` group is graded as a set. Each distinct correct letter among the group's responses earns 1 mark. The order of the slots does not matter, a repeated letter counts once, and the group can earn at most `n_correct` marks.

| Correct set | Responses for the 2 slots | Marks |
|---|---|---|
| {B, D} | D, B | 2 |
| {B, D} | B, C | 1 |
| {B, D} | B, B | 1 (B counts once) |

- **R-GRD-32** In a `matching` group with `allow_reuse` false, a learner may submit the same letter for several items, but among the questions that share that letter only the first one (lowest number) can earn a mark, and only if that letter is its correct answer. With `allow_reuse` true, each question is marked on its own.

| Keys | Responses | Marks |
|---|---|---|
| Q17 = C, Q18 = A | Q17 C, Q18 A | Q17 1, Q18 1 |
| Q17 = C, Q18 = A | Q17 C, Q18 C | Q17 1, Q18 0 |
| Q17 = C, Q18 = A | Q17 A, Q18 A | Q17 0, Q18 0 (A is used first by Q17, which is wrong; see open question in README.md) |

## 6. Scores and band estimate

- **R-GRD-40** The raw score is the sum of marks. The band estimate is looked up in the table in MASTER_CONTEXT §8 (`band_table.json`); it is not defined in this Rule Book. It is computed only for attempts that include all 4 sections (40 questions), is always labelled Estimated, and is null with the label "Below Band 4 (no estimate)" for the lowest raw scores in that table.

| Attempt | Shown |
|---|---|
| Full test, raw 31 | raw 31/40 and the estimated band from §8 |
| Section 2 only, 7 correct | 7/10 and 70% accuracy, no band |
| Full test, raw 9 | raw 9/40 and "Below Band 4 (no estimate)" |

- **R-GRD-41** Section scores are the marks earned in each section. Accuracy per question type is calculated from the questions of that type in the attempt.

| Attempt | Shown |
|---|---|
| Section 1: 8 correct | Section 1 score 8/10 |
| 5 mcq_single questions, 3 correct | mcq_single accuracy 60% |
