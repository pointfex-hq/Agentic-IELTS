import { createElement } from "react";
import { Labelling } from "./choice/labelling";
import { MultiChoice, SingleChoice } from "./choice/multiple-choice";
import { ChoiceSelectionGroup } from "./choice/selection-group";
import { PromptCompletion } from "./completion/prompt";
import { TemplateCompletion } from "./completion/template";
import type { QuestionRendererComponent, QuestionRendererProps, QuestionType } from "./types";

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
};

/** Mount once per question group (MASTER_CONTEXT §12). */
export function QuestionRenderer(props: QuestionRendererProps) {
  const type = props.group.type;
  if (Object.hasOwn(questionRendererRegistry, type)) return createElement(questionRendererRegistry[type], props);
  return createElement("p", { role: "alert", className: "rounded border border-line p-3 text-ink" }, "Unsupported question type: " + type);
}
