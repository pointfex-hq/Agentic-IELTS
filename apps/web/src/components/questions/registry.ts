import { createElement } from "react";
import { BankCompletion } from "./choice/bank-completion";
import { Labelling } from "./choice/labelling";
import { MultiChoice, SingleChoice } from "./choice/multiple-choice";
import { ChoiceSelectionGroup } from "./choice/selection-group";
import { TrueFalse } from "./choice/true-false";
import { PromptCompletion } from "./completion/prompt";
import { TemplateCompletion } from "./completion/template";
import type { QuestionRendererComponent, QuestionRendererProps, QuestionType } from "./types";

function UnsupportedQuestionType({ group }: QuestionRendererProps) {
  return createElement("p", { role: "alert", className: "rounded border border-line p-3 text-ink" }, "Unsupported question type: " + group.type);
}

export const questionRendererRegistry: Record<QuestionType, QuestionRendererComponent> = {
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
  // Reading types: unimplemented renderers retain task-specific placeholders.
  true_false_not_given: TrueFalse,
  yes_no_not_given: TrueFalse,
  matching_headings: UnsupportedQuestionType, // TODO(R-32)
  matching_information: UnsupportedQuestionType, // TODO(R-32)
  matching_features: UnsupportedQuestionType, // TODO(R-32)
  matching_sentence_endings: UnsupportedQuestionType, // TODO(R-32)
  summary_completion_bank: BankCompletion,
  diagram_label_completion: UnsupportedQuestionType, // TODO(R-45)
};

/** Mount once per question group (MASTER_CONTEXT §12). */
export function QuestionRenderer(props: QuestionRendererProps) {
  const type = props.group.type;
  if (Object.hasOwn(questionRendererRegistry, type)) return createElement(questionRendererRegistry[type], props);
  return createElement(UnsupportedQuestionType, props);
}
