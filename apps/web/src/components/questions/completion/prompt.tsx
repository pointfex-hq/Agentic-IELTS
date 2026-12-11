import { wordLimitInstruction, type QuestionRendererProps } from "../types";
import { CompletionInput } from "./text-input";

export function PromptCompletion(props: QuestionRendererProps) {
  const label = typeof props.question.prompt.label === "string" ? props.question.prompt.label : "Answer";
  const instruction = wordLimitInstruction(props.group.word_limit);
  return <section className="space-y-3" aria-label={`${props.question.type} question ${props.question.number ?? ""}`}>
    {instruction && <p className="font-semibold text-ink">{instruction}</p>}
    <p className="text-ink">{label} <CompletionInput {...props} /></p>
  </section>;
}
