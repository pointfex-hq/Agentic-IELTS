import { createElement } from "react";
import { PromptCompletion } from "./completion/prompt";
import { TemplateCompletion } from "./completion/template";
import type { CompletionQuestionType, QuestionRendererComponent, QuestionRendererProps } from "./types";

export const questionRendererRegistry: Record<CompletionQuestionType, QuestionRendererComponent> = {
  form_completion: TemplateCompletion,
  note_completion: TemplateCompletion,
  table_completion: TemplateCompletion,
  flow_chart_completion: TemplateCompletion,
  summary_completion: TemplateCompletion,
  sentence_completion: PromptCompletion,
  short_answer: PromptCompletion,
};

export function QuestionRenderer(props: QuestionRendererProps) {
  const Renderer = questionRendererRegistry[props.question.type as CompletionQuestionType];
  if (!Renderer) return createElement("p", { role: "alert", className: "rounded border border-line p-3 text-ink" }, `Unsupported question type: ${props.question.type}`);
  return createElement(Renderer, props);
}
