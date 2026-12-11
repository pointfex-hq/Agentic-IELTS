import type { components } from "@/lib/api/schema";

export type QuestionGroup = components["schemas"]["GroupPublic"];
export type Question = components["schemas"]["QuestionPublic"];
export type QuestionType = components["schemas"]["QuestionType"];

export type TextAnswer = { text: string };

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
  const words = wordLimit.max_words === 1 ? "ONE WORD" : wordLimit.max_words === 2 ? "TWO WORDS" : `${wordLimit.max_words} WORDS`;
  return `NO MORE THAN ${words}${wordLimit.allow_number ? " AND/OR A NUMBER" : ""}`;
}

export function textAnswer(text: string): TextAnswer {
  return { text };
}

export function trimmedTextAnswer(text: string): TextAnswer {
  return textAnswer(text.trim());
}
