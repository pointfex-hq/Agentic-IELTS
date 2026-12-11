import type { components } from "@/lib/api/schema";

export type QuestionGroup = components["schemas"]["GroupPublic"];
export type Question = components["schemas"]["QuestionPublic"];
export type QuestionType = components["schemas"]["QuestionType"];

export type TextAnswer = components["schemas"]["TextAnswer"];
export type ChoiceAnswer = components["schemas"]["ChoiceAnswer"];
export type Answer = TextAnswer | ChoiceAnswer;

/** MASTER_CONTEXT §12: a renderer draws one whole question group. */
export type QuestionRendererProps = {
  group: QuestionGroup;
  /** Current answers indexed by question id. */
  answers: Readonly<Partial<Record<string, Answer>>>;
  /** Store one question's answer. Clearing emits `{text: ""}` or `{choice: ""}`. */
  onChange: (questionId: string, answer: Answer) => void;
  disabled: boolean;
};

export type QuestionRendererComponent = (props: QuestionRendererProps) => React.ReactElement;

export const completionQuestionTypes = [
  "form_completion",
  "note_completion",
  "table_completion",
  "flow_chart_completion",
  "summary_completion",
  "sentence_completion",
  "short_answer",
] as const;

export type CompletionQuestionType = (typeof completionQuestionTypes)[number];

export function wordLimitInstruction(wordLimit: QuestionGroup["word_limit"]) {
  if (!wordLimit) return null;
  const numberWords = ["ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN"];
  const count = numberWords[wordLimit.max_words] ?? String(wordLimit.max_words);
  if (wordLimit.max_words === 1) return `ONE WORD ${wordLimit.allow_number ? "AND/OR A NUMBER" : "ONLY"}`;
  return `NO MORE THAN ${count} WORDS${wordLimit.allow_number ? " AND/OR A NUMBER" : ""}`;
}

export function textAnswer(text: string): TextAnswer {
  return { text };
}

export function trimmedTextAnswer(text: string): TextAnswer {
  return textAnswer(text.trim());
}

export function textValue(answer: Answer | undefined) {
  return answer && "text" in answer ? answer.text : "";
}

export function questionRangeLabel(group: QuestionGroup) {
  const numbers = group.questions.flatMap(({ number }) => number === null ? [] : [number]);
  if (!numbers.length) return "Questions";
  const first = Math.min(...numbers);
  const last = Math.max(...numbers);
  return first === last ? `Question ${first}` : `Questions ${first}–${last}`;
}
