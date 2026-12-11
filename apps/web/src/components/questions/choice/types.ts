import type { components } from "@/lib/api/schema";

import type { CompletionQuestionType, QuestionGroup, QuestionType, TextAnswer } from "../types";

export type ChoiceAnswer = components["schemas"]["ChoiceAnswer"];
export type ChoiceQuestionType = Exclude<QuestionType, CompletionQuestionType>;
export type ChoiceOption = NonNullable<QuestionGroup["options"]>[number];

export type ChoiceRendererProps = {
  group: QuestionGroup;
  answers: Readonly<Partial<Record<string, ChoiceAnswer | TextAnswer>>>;
  onChange: (questionId: string, answer: ChoiceAnswer) => void;
  disabled: boolean;
};
