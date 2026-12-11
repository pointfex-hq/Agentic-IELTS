import type { components } from "@/lib/api/schema";

export type QuestionGroup = components["schemas"]["GroupPublic"];
export type Question = components["schemas"]["QuestionPublic"];
export type QuestionType = components["schemas"]["QuestionType"];

export type TextAnswer = components["schemas"]["TextAnswer"];

export type QuestionRendererProps = {
  group: QuestionGroup;
  question: Question;
  value: TextAnswer | undefined;
  onChange: (answer: TextAnswer) => void;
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
