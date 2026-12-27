# Reading passage and question generation

Follow [Reading master context](../../MASTER_CONTEXT_READING.md) §§R1, R2, R5 and R8. The [structure rules](structure.md) define test shape and the [grading rules](grading.md) define what earns a mark.

## Rules for all groups

- **RD-GEN-01** Write original passages, questions and options from the topic and fact sheet. Use newly written examples and ideas expressed in your own words. Avoid copying or closely paraphrasing published material, including IELTS and Cambridge tests.
- **RD-GEN-02** Make each item answerable from its passage alone. Give each answer slot one unambiguous key. Accepted text variants represent the same answer. A multi-select stem may have several distinct correct choices, with one slot per choice.
- **RD-GEN-03** Paraphrase stems, statements, options and completion context. The validator rejects eight or more consecutive normalised words copied from the passage. Preserve the answer-bearing source wording for text keys and the private evidence quote.
- **RD-GEN-04** Use direct stems and explicit instructions. Avoid trick wording, accidental clues, double negatives and distractors that can also be justified. Keep near-miss options plausible and explain why they fail in the private distractor note.
- **RD-GEN-05** Use the group and section counts in the blueprint. Within a group, order evidence by paragraph and then character offset for factual statements, claims, multiple-choice questions and completion types. The matching types may move between paragraphs in a different order. For short answers, use the same reading order as authoring guidance.
- **RD-GEN-06** Attach text evidence to every question. Name the paragraph and quote an exact answer-bearing span from that paragraph. Let code locate the quote with the contract's normalisation and calculate its offsets in the original paragraph. A fuzzy match cannot establish evidence.
- **RD-GEN-07** Set the evidence role to `supports` for ordinary answers and for TRUE or YES, and to `contradicts` for FALSE or NO. For NOT GIVEN, quote the nearest relevant sentence as `anchor` and explain the missing information in the distractor note.
- **RD-GEN-08** For typed answers, use words or a number supported by the passage, set the group word limit, and include the key and legitimate variants that fit that limit. Shared automatic number and spelling variants follow RD-GRD-03. Use each question ID once in a group template, with one gap per answer slot.
- **RD-GEN-09** Use the fact sheet to cover planned claims and keep planned absences genuinely absent. Check the passage for correct section length, consecutive paragraph labels, prohibited terms and any passage sentence that copies eight or more words verbatim from the fact sheet.
- **RD-GEN-10** Check evidence, group order, option counts, blueprint counts and answer limits before saving. Both blind solvers must agree with the key. Flag missing, ambiguous or unsupported evidence for correction under §R8.
- **RD-GEN-11** Assign difficulty based on the reading work required, from direct retrieval to connecting a paraphrase or following an argument. Use the difficulty ladder in RD-STR-05 and keep difficulty and answer-bearing metadata private.

## `true_false_not_given`

- **RD-GEN-12** Write one factual statement per allocated question. Key it `TRUE` when the passage supports it, `FALSE` when the passage contradicts it, and `NOT_GIVEN` when it settles neither. Use RD-GEN-07 for the quote and role. For groups of six or more, use each key at least twice and at most half the time. A plausible but absent detail is NOT GIVEN. Keep each statement to a single claim.

## `yes_no_not_given`

- **RD-GEN-13** Write one claim about the writer's view per allocated question. Use `YES` for agreement, `NO` for rejection and `NOT_GIVEN` for a position the writer does not express. Apply RD-GEN-07 and the same six-or-more balance as RD-GEN-12. Distinguish the writer's stance from a view the writer attributes to someone else.

## `matching_headings`

- **RD-GEN-14** Use one item per distinct paragraph in the allocation. Give each heading a lowercase Roman numeral, with at least two more headings than items and no shared first four words between headings. Keep reuse disabled. Quote the span that best supports the paragraph's main idea. Build extra headings around tempting details or a different focus and check that only one heading fits each paragraph.

## `matching_information`

- **RD-GEN-15** Use one item per specific fact, example, reason or explanation in the allocation. Offer paragraph letters as options and permit reuse by default under §R2. Cite the sentence or span containing the requested detail. Avoid broad theme labels and details repeated in several option paragraphs.

## `mcq_multi`

- **RD-GEN-16** Write a shared stem and five to seven distinct options. State the number to select, set `n_correct` to that number, and allocate one question slot per correct option. Give each correct choice its own supporting quote. Avoid overlapping options that give the same answer or a correct choice that depends on an unstated condition.

## `mcq_single`

- **RD-GEN-17** Write one stem per allocated question, each in its own group, and offer three or four distinct options with exactly one correct choice. Quote the evidence that distinguishes the answer from the alternatives. Keep distractors comparable in form and level of detail. Avoid options that differ only through a clue in their wording.

## `matching_features`

- **RD-GEN-18** Write one statement per allocated item and label the features with letters beginning at `A`. Specify reuse in the instructions. Quote the words that establish the relationship between the feature and statement. Check that two features cannot satisfy the same statement.

## `matching_sentence_endings`

- **RD-GEN-19** Write one sentence beginning per allocated item and provide more lettered endings than items, with reuse disabled. Cite the span that supports the joined sentence. Make distractor endings grammatically plausible. Only one ending should preserve the meaning of each sentence.

## `summary_completion_bank`

- **RD-GEN-20** Use one gap per allocated question in a paraphrased summary and supply a lettered bank with two extra entries as specified by the R-18 authoring prompt. Keep reuse disabled. Quote the passage span supporting the bank entry for each gap. Check grammar and meaning so two entries cannot fill the same gap.

## `sentence_completion`

- **RD-GEN-21** Write one sentence and one gap per allocated question. Paraphrase the context around the gap and retain the source answer. Apply RD-GEN-08 and quote the supporting words in context. Avoid a sentence that can be completed with a different fact or grammatical form.

## `summary_completion`

- **RD-GEN-22** Write a short paraphrase of a coherent part of the passage, with one gap per allocated question and a clear word limit. Trace each gap to its supporting passage span under RD-GEN-08. Keep the summary readable and avoid adjacent gaps that make the required phrase unclear.

## `note_completion`

- **RD-GEN-23** Organise paraphrased notes under short labels and place one gap per allocated question. Quote the supporting words under RD-GEN-08. Keep each gap tied to a single fact. Use labels to distinguish similar dates, places or steps.

## `table_completion`

- **RD-GEN-24** Use labelled rows and columns for comparable information and one answer slot per allocated cell. Apply RD-GEN-08 and cite the fact for the specific row and column. Keep units explicit and avoid blank cells that admit values from another row.

## `flow_chart_completion`

- **RD-GEN-25** Lay out a sequence of labelled steps with one gap per allocated question. Apply RD-GEN-08 and quote words that identify each action or result. Keep step order clear and avoid parallel or optional actions that could reasonably fill the same gap.

## `short_answer`

- **RD-GEN-26** Ask one direct question per allocated slot with a single short fact or phrase as the answer. State the word or number limit and cite the source span under RD-GEN-08. Avoid prompts that call for several facts, outside knowledge or a full explanation.

## `diagram_label_completion`

- **RD-GEN-27** Use this stretch type when an original diagram asset and `image_key` are available. Use one numbered label slot per allocated question. Apply RD-GEN-08 and cite the passage text that identifies the labelled part or relationship. Place pointers unambiguously and check that a neighbouring part cannot take the same label.
