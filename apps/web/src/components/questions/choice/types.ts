import type { CompletionQuestionType, QuestionGroup, QuestionRendererProps, QuestionType } from "../types";

export type { ChoiceAnswer } from "../types";
export type ChoiceQuestionType = Exclude<QuestionType, CompletionQuestionType>;
export type ChoiceOption = NonNullable<QuestionGroup["options"]>[number];

export type ChoiceRendererProps = QuestionRendererProps;
