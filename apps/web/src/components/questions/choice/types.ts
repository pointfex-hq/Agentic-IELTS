import type { components } from "@/lib/api/schema";

import type { CompletionQuestionType, QuestionGroup, QuestionRendererProps, QuestionType } from "../types";

export type ChoiceAnswer = components["schemas"]["ChoiceAnswer"];
export type ChoiceQuestionType = Exclude<QuestionType, CompletionQuestionType>;
export type ChoiceOption = NonNullable<QuestionGroup["options"]>[number];

export type ChoiceRendererProps = Omit<QuestionRendererProps, "value" | "onChange"> & {
  value: ChoiceAnswer | undefined;
  /** Current group answers indexed by question ID. */
  answers: Readonly<Partial<Record<string, ChoiceAnswer>>>;
  /** Store a slot's answer locally. Undefined clears the slot. */
  onChange: (answer: ChoiceAnswer | undefined, questionId: string) => void;
};
