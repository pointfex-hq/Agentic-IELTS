import { createElement } from "react";
import { Labelling } from "./choice/labelling";
import { MultiChoice, SingleChoice } from "./choice/multiple-choice";
import { ChoiceSelectionGroup } from "./choice/selection-group";
import type { ChoiceQuestionType, ChoiceRendererProps } from "./choice/types";
import { PromptCompletion } from "./completion/prompt";
import { TemplateCompletion } from "./completion/template";
import { completionQuestionTypes } from "./types";
import type { CompletionQuestionType, QuestionRendererComponent, QuestionRendererProps, QuestionType } from "./types";

type Registry = Record<CompletionQuestionType, QuestionRendererComponent>
  & Record<ChoiceQuestionType, (props: ChoiceRendererProps) => React.ReactElement>;

export const questionRendererRegistry: Registry = {
  form_completion: TemplateCompletion,
  note_completion: TemplateCompletion,
  table_completion: TemplateCompletion,
  flow_chart_completion: TemplateCompletion,
  summary_completion: TemplateCompletion,
  sentence_completion: PromptCompletion,
  short_answer: PromptCompletion,
  mcq_single: SingleChoice,
  mcq_multi: MultiChoice,
  matching: ChoiceSelectionGroup,
  map_labelling: Labelling,
  plan_labelling: Labelling,
  diagram_labelling: Labelling,
};

function isCompletionType(type: QuestionType): type is CompletionQuestionType {
  return completionQuestionTypes.some((completionType) => completionType === type);
}

export function QuestionRenderer(props: QuestionRendererProps | ChoiceRendererProps) {
  const type = props.question.type;
  if (props.group.type === type) {
    if (isCompletionType(type)) {
      if (!("answers" in props)) return createElement(questionRendererRegistry[type], props);
    } else if ("answers" in props && Object.hasOwn(questionRendererRegistry, type)) {
      return createElement(questionRendererRegistry[type], props);
    }
  }
  return createElement("p", { role: "alert", className: "rounded border border-line p-3 text-ink" }, "Unsupported question type: " + type);
}
