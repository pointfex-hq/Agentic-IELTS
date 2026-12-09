# Rule Book: Writing scripts and questions (R-GEN)

Used by the script generator (L-13), the question generator (L-14), key and evidence extraction (L-15), the validator (L-16) and human reviewers (L-18). Prompts cite these rules by ID.
Normative sources: MASTER_CONTEXT §4, §6, §9. Marking rules referred to here are in grading.md.

Rules use **must** (checked by code or by the validator) and **should** (checked by reviewers).
IDs are grouped in blocks (general 01-29, scripts 30-49, one block of ten per question type from 50) so new rules can be added without renumbering.

## 1. General rules for every question

- **R-GEN-01** All scripts, questions, options and templates must be original. Never copy or closely imitate text from Cambridge, IELTS or other published test materials. People, businesses, streets and phone numbers are invented.
- **R-GEN-02** Every answer must be stated in the audio. A learner who hears the audio once must be able to find it without outside knowledge.
- **R-GEN-03** Question wording must paraphrase the audio. Question text, prompts, options and templates must not copy 8 or more consecutive words from the transcript (the validator rejects this, §9).
- **R-GEN-04** Within a group, answers are heard in question-number order. Exceptions: the slots of an `mcq_multi` group (graded as a set), and the order of the *options* in matching and labelling groups, which may be in any order.
- **R-GEN-05** Each question must be answerable on its own. One question must not reveal the answer to another.
- **R-GEN-06** Each question must have exactly one correct answer. For text answers, all acceptable surface forms of that one answer are listed in `accepted_answers` (R-GEN-10). The solver check (L-16) must reach the same answer.
- **R-GEN-07** For text-answer types the answer is made of words that are actually spoken in the audio. Only the surrounding prompt is paraphrased.
- **R-GEN-08** A text answer must fit the gap grammatically and in meaning. Reading the completed prompt aloud must give a correct sentence or note.
- **R-GEN-09** `correct_answer` must respect the group's `word_limit` when counted as in R-GRD-12 and R-GRD-13. The validator rejects keys that break the limit.
- **R-GEN-10** `accepted_answers` must contain `correct_answer` and every other form a careful listener could correctly write. Examples: other date, time or price formats; a hyphenated and an unhyphenated spelling (only if both fit the limit); a leading "the" or "a" (only if it fits the limit); a plural form if the audio supports both. Do not list misspellings. Do not list capitalisation variants, UK/US pairs from `uk_us.json`, or integers 0-100 written as words or digits: the grader adds those automatically (R-GRD-10, R-GRD-21, R-GRD-22).
- **R-GEN-11** Every distractor must be clearly ruled out in the audio: it is corrected, rejected, belongs to something else, or is mentioned as a past or future possibility. The ruling-out is described in `distractor_note`.
- **R-GEN-12** Difficulty uses a 1-5 scale. 1: answer stated directly with the same key words, no distractor. 2: light paraphrase, no distractor. 3: clear paraphrase and one distractor. 4: paraphrase plus a distractor that is corrected after it is said, or an answer spread over two adjacent sentences. 5: strong paraphrase, several distractors, or an answer signalled only by meaning. The per-type rules below refine this scale.
- **R-GEN-13** Group instructions must state the word limit exactly as `word_limit` defines it, in capitals: ONE WORD ONLY (1, no number); ONE WORD AND/OR A NUMBER (1, number); NO MORE THAN TWO WORDS (2, no number); NO MORE THAN TWO WORDS AND/OR A NUMBER (2, number); NO MORE THAN THREE WORDS (3, no number). Choice groups state the letters, for example "Choose the correct letter, A, B or C." or "Choose TWO letters, A-E."
- **R-GEN-14** `prompt` uses the keys from §6: `{"label": ...}` for text-answer types, `{"stem": ...}` for `mcq_single` and `mcq_multi`, `{"item": ...}` for matching and labelling types.
- **R-GEN-15** When a group has a `template`, every question appears in it exactly once as `{{Q:<question_id>}}`, the template makes sense with the gaps empty, and the non-gap text is paraphrased (R-GEN-03).
- **R-GEN-16** `evidence.quote` must be copied exactly from the transcript and contain the answer-bearing words. `evidence.start_s` and `evidence.end_s` cover the turn (MVP) or the words (later) that contain the quote (§9).
- **R-GEN-17** Topics must be neutral and suitable for an international audience. Avoid violence, politics, religion, medical trauma, and knowledge that only one culture would have.
- **R-GEN-18** Over a full test, correct option letters in choice groups should be spread out: no single letter should be the key for more than 40% of choice questions.

## 2. Script-writing rules

### 2.1 All sections

- **R-GEN-30** Scripts sound like natural speech: contractions, short turns, occasional fillers ("right", "let me see") and polite repair. Fillers must not hide answer-bearing words.
- **R-GEN-31** Scripts contain only spoken words with a speaker label per turn. No stage directions, sound effects, markup or bracketed notes (`check_script`, §9).
- **R-GEN-32** Each answer-bearing fact is stated clearly once. If it is repeated, the repetition must not change it.
- **R-GEN-33** Script length and speaker count follow R-STR-14 and R-STR-30. Answers are spaced as in R-STR-32.

### 2.2 Section 1

- **R-GEN-34** Any name or uncommon word the learner must write is spelled letter by letter in the audio, for example "That's Pemberton, P-E-M-B-E-R-T-O-N".
- **R-GEN-35** Numbers are said the way people really say them: phone numbers in groups, "double five", prices as "seven fifty", dates as "the fourteenth of March". Each Section 1 script includes at least one natural self-correction ("the twelfth, sorry, no, the fourteenth") that acts as a distractor.

### 2.3 Section 2

- **R-GEN-36** The speaker addresses an audience and moves through the content in a predictable order (for example, room by room or day by day). Map and plan scripts give directions from a clear starting point that is marked on the image.

### 2.4 Section 3

- **R-GEN-37** Speakers are introduced by name early, have clearly different voices, and take turns that show opinion, agreement and disagreement. At least one answer depends on who finally agrees with whom.

### 2.5 Section 4

- **R-GEN-38** The lecture uses signposting to mark its structure ("first", "turning now to", "the second factor", "to sum up"). A signpost is heard before each new part that contains answers.
- **R-GEN-39** Technical terms that are answers are defined or explained in plain language in the audio. The lecture is academic in tone but needs no specialist knowledge.

## 3. Question types

Each type has the same seven parts: how to write it, answer length, paraphrase, distractors, order, difficulty, common mistakes.

### form_completion

- **R-GEN-50** *How to write.* A form that one speaker fills in during a Section 1 transaction (booking, registration, membership). Gap labels are short field names ("Postcode", "Date of arrival"). One or two completed fields may be shown as an example.
- **R-GEN-51** *Answer length.* Usually ONE WORD AND/OR A NUMBER, at most TWO WORDS AND/OR A NUMBER. Answers are names, numbers, dates, short nouns.
- **R-GEN-52** *Paraphrase.* Field labels may use plain everyday words, because forms are literal. The challenge comes from spelling, numbers and corrections, not from paraphrase.
- **R-GEN-53** *Distractors.* Use corrections (a date changed), two similar values (an old and a new phone number) or an option that is offered and declined (R-GEN-11).
- **R-GEN-54** *Order.* Fields appear in the form in the order they are discussed.
- **R-GEN-55** *Difficulty.* 1-2: common word or simple number. 3: spelled name or a number with one correction. 4-5: several corrections or numbers said in groups.
- **R-GEN-56** *Common mistakes.* A field whose full answer is too long for the limit (a whole street address); answers that are only implied, never said; two gaps answered in the same breath.

### note_completion

- **R-GEN-60** *How to write.* Notes with a heading, sub-headings and short bullet points that summarise a talk (usually Sections 2 or 4). Notes use short note-style phrases, not full sentences.
- **R-GEN-61** *Answer length.* ONE WORD ONLY to NO MORE THAN TWO WORDS, optionally AND/OR A NUMBER.
- **R-GEN-62** *Paraphrase.* The note around each gap restates the audio in other words. The answer word itself is heard (R-GEN-07).
- **R-GEN-63** *Distractors.* Mention other items of the same category near the answer (two materials, two days) and rule them out.
- **R-GEN-64** *Order.* Notes follow the order of the talk, top to bottom.
- **R-GEN-65** *Difficulty.* 2: key word close to the note wording. 3-4: paraphrased note and a nearby distractor. 5: the answer is a less frequent word heard once after a paraphrased cue.
- **R-GEN-66** *Common mistakes.* Notes copying whole sentences from the script; a gap answer that does not fit the note grammatically; more than one gap per bullet.

### table_completion

- **R-GEN-70** *How to write.* A table comparing several items (classes, trips, products) under clear column headings. Every gap is a single cell.
- **R-GEN-71** *Answer length.* ONE WORD AND/OR A NUMBER, at most TWO WORDS AND/OR A NUMBER. The answer matches the column's category (a day in the Day column).
- **R-GEN-72** *Paraphrase.* Row and column headings may be plain. Filled cells next to a gap must not give the answer away.
- **R-GEN-73** *Distractors.* Mention a value that belongs to another row or another column (a member price beside the standard price).
- **R-GEN-74** *Order.* The audio goes through the table row by row, left to right. Gaps are numbered in that reading order.
- **R-GEN-75** *Difficulty.* 2: value read out directly. 3-4: value must be told apart from a neighbouring row's value. 5: the value is given as a change ("two pounds more than the yoga class").
- **R-GEN-76** *Common mistakes.* Two gaps in one cell; column headings that allow two kinds of answer; answers that can be worked out from the rest of the table.

### flow_chart_completion

- **R-GEN-80** *How to write.* A chart of the steps of a process or procedure, in boxes joined by arrows. Each gap is the key word of one step. The answer is written by the learner; no list of options is given (this is a text-answer type).
- **R-GEN-81** *Answer length.* ONE WORD ONLY or NO MORE THAN TWO WORDS.
- **R-GEN-82** *Paraphrase.* Step wording paraphrases the lecture. The gap word is spoken.
- **R-GEN-83** *Distractors.* Mention an optional or old step that is not part of the process described, or a step done in a different situation.
- **R-GEN-84** *Order.* Boxes follow the order of the process, which is also the order of the audio.
- **R-GEN-85** *Difficulty.* 2-3: step named directly. 4-5: step described in more than one sentence, or with a step that the speaker says is skipped.
- **R-GEN-86** *Common mistakes.* Steps out of audio order; gaps that can be filled from general knowledge of the process without listening.

### summary_completion

- **R-GEN-90** *How to write.* A short paragraph (60-120 words) that summarises one part of the audio, with gaps in it. The learner writes the answers; no list of options is given (this is a text-answer type).
- **R-GEN-91** *Answer length.* ONE WORD ONLY or NO MORE THAN TWO WORDS.
- **R-GEN-92** *Paraphrase.* The summary is a strong paraphrase: different sentence structure and vocabulary from the audio, while the answer word is heard.
- **R-GEN-93** *Distractors.* Mention a related word in the same part of the audio that does not fit the gap's meaning or grammar.
- **R-GEN-94** *Order.* Gaps in the summary follow the order of the audio.
- **R-GEN-95** *Difficulty.* Usually 3-5, because of the paraphrase.
- **R-GEN-96** *Common mistakes.* A summary that adds facts not in the audio; gaps answerable from grammar alone; two gaps in one short sentence.

### sentence_completion

- **R-GEN-100** *How to write.* Separate sentences, each with one gap, usually near the end of the sentence. Each sentence tests one fact or idea.
- **R-GEN-101** *Answer length.* NO MORE THAN TWO WORDS or THREE WORDS, optionally AND/OR A NUMBER.
- **R-GEN-102** *Paraphrase.* The sentence restates the audio in different words. The answer is heard.
- **R-GEN-103** *Distractors.* Mention a second candidate that fits the sentence grammatically but is rejected or refers to something else.
- **R-GEN-104** *Order.* Sentences follow the order of the audio.
- **R-GEN-105** *Difficulty.* 2: near-literal cue. 3-4: paraphrase with one distractor. 5: idea restated with different structure (for example, active to passive).
- **R-GEN-106** *Common mistakes.* The gap at the start of the sentence; sentences that are true for more than one answer; the gap repeating a word already in the sentence.

### short_answer

- **R-GEN-110** *How to write.* A direct question that starts with What, Which, Where, When, Who or How many/much, put in `prompt.label`. Each question has one answer: do not ask the learner to list several items in one question.
- **R-GEN-111** *Answer length.* NO MORE THAN TWO WORDS or THREE WORDS, optionally AND/OR A NUMBER. The answer is a noun phrase or number heard in the audio.
- **R-GEN-112** *Paraphrase.* The question paraphrases the audio and must not contain the answer's key words.
- **R-GEN-113** *Distractors.* Mention another item of the same kind (another tool, another place) and rule it out.
- **R-GEN-114** *Order.* Questions follow the order of the audio.
- **R-GEN-115** *Difficulty.* 2: short fact after a clear cue. 3-4: paraphrased question with a distractor. 5: the answer must be picked from a contrast ("not the X, but the Y").
- **R-GEN-116** *Common mistakes.* Yes/no or "why" questions; questions whose natural answer is a full sentence; questions answerable from general knowledge.

### mcq_single

- **R-GEN-120** *How to write.* One question per group, because options live on the group (§6). The stem is a question or an unfinished sentence. Use 3 options, A-C, of similar length and form.
- **R-GEN-121** *Answer length.* The learner chooses one letter. The key is one option key.
- **R-GEN-122** *Paraphrase.* The correct option expresses the audio's meaning in different words. Wrong options may reuse words heard in the audio, so word-matching alone does not work.
- **R-GEN-123** *Distractors.* Each wrong option is mentioned or suggested in the audio and then ruled out (R-GEN-11). Do not use "all of the above" or "none of the above".
- **R-GEN-124** *Order.* Consecutive `mcq_single` groups follow the order of the audio. Option order within a question is free; spread the keys (R-GEN-18).
- **R-GEN-125** *Difficulty.* 2: key uses close wording, distractors not mentioned. 3-4: all options mentioned, key paraphrased. 5: the key depends on a change of mind or an implied opinion.
- **R-GEN-126** *Common mistakes.* One option much longer than the others; two options that are both partly true; a stem that gives the answer away.

### mcq_multi

- **R-GEN-130** *How to write.* A stem such as "Which TWO ... ?" with 5 options (A-E). `n_correct` equals the number of correct options (2 by default) and the group has exactly that many questions, all with the same stem (§6).
- **R-GEN-131** *Answer length.* The learner chooses `n_correct` letters. Each question slot's key is a different correct option.
- **R-GEN-132** *Paraphrase.* Options paraphrase what is said; correct options are not stated with the same words as the option.
- **R-GEN-133** *Distractors.* Every wrong option is mentioned and ruled out, or applies to a different time, person or place.
- **R-GEN-134** *Order.* The slots are graded as a set (R-GRD-31), so slot order does not matter. Correct options are heard within one continuous part of the audio.
- **R-GEN-135** *Difficulty.* 3: two correct options stated clearly and three distractors mentioned briefly. 4-5: distractors discussed at length, or an option first accepted and then rejected.
- **R-GEN-136** *Common mistakes.* Options that are not mentioned at all; a third option that is arguably also correct; the same correct option used for two slots.

### matching

- **R-GEN-140** *How to write.* A list of items (`prompt.item`) to be matched to a list of options (for example, rooms to features, people to opinions). Instructions say what the options describe.
- **R-GEN-141** *Answer length.* The learner chooses one option letter per item. When `allow_reuse` is false, there must be at least one more option than items, so the last item cannot be answered by elimination. `allow_reuse` is true only when the instructions say a letter may be used more than once.
- **R-GEN-142** *Paraphrase.* Options paraphrase what is said about each item.
- **R-GEN-143** *Distractors.* Each item's description should also touch on an option that belongs to a neighbouring item, then rule it out.
- **R-GEN-144** *Order.* Items are listed and numbered in audio order. Options are in an order unrelated to the audio (for example, alphabetical).
- **R-GEN-145** *Difficulty.* 2-3: each item discussed separately with clear paraphrase. 4-5: items discussed together, or an option first linked to one item and then moved to another.
- **R-GEN-146** *Common mistakes.* Options that fit more than one item; options in audio order; an item whose description never touches on any option.

### map_labelling

- **R-GEN-150** *How to write.* A map (`image_key`) with letters on locations. Items are named places; options are the letters (A-H). The map marks a starting point and a direction of travel, and the audio uses it.
- **R-GEN-151** *Answer length.* The learner chooses one letter per item. Use at least two more letters than items.
- **R-GEN-152** *Paraphrase.* The audio gives directions and positions ("just past the bridge, on your left") rather than naming the letter.
- **R-GEN-153** *Distractors.* Mention places close to the correct location, or a place that used to be there or will be moved.
- **R-GEN-154** *Order.* Items are numbered in the order the speaker reaches them.
- **R-GEN-155** *Difficulty.* 2: one clear landmark. 3-4: two position clues combined. 5: a position given relative to another item's location.
- **R-GEN-156** *Common mistakes.* Directions from a point that is not on the map; two letters that both fit the description; a map image that does not match the script.

### plan_labelling

- **R-GEN-160** *How to write.* A floor plan of a building or site (`image_key`) with letters on rooms or areas. The entrance is marked. Items are rooms or facilities; options are the letters.
- **R-GEN-161** *Answer length.* The learner chooses one letter per item. Use at least two more letters than items.
- **R-GEN-162** *Paraphrase.* The audio describes positions relative to the entrance, corridors and other rooms.
- **R-GEN-163** *Distractors.* Mention a neighbouring room, or a room that is being moved or closed.
- **R-GEN-164** *Order.* Items are numbered in the order the speaker describes them, usually from the entrance outwards.
- **R-GEN-165** *Difficulty.* 2: room next to the entrance. 3-4: two clues combined. 5: position given relative to another item's room.
- **R-GEN-166** *Common mistakes.* Left and right described without saying which way the listener is facing; an unmarked entrance; a plan image that does not match the script.

### diagram_labelling

- **R-GEN-170** *How to write.* A diagram of a device, structure or natural process (`image_key`) with letters on parts. Items are part names; options are the letters. The audio explains what each part does and where it is.
- **R-GEN-171** *Answer length.* The learner chooses one letter per item. Use at least one more letter than items.
- **R-GEN-172** *Paraphrase.* The audio uses position and function ("the part at the top that stops leaves getting in") rather than letters.
- **R-GEN-173** *Distractors.* Mention neighbouring parts, or a part found only in another version of the device.
- **R-GEN-174** *Order.* Items are numbered in the order the parts are explained.
- **R-GEN-175** *Difficulty.* 2-3: position stated directly. 4-5: position must be worked out from function or from another part.
- **R-GEN-176** *Common mistakes.* Parts too small to tell apart on the image; a description that needs specialist knowledge; a diagram image that does not match the script.
