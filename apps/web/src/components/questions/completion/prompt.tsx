import { questionRangeLabel, type QuestionRendererProps } from "../types";
import { GroupInstructions } from "./group-instructions";
import { CompletionInput } from "./text-input";

/** Sentence completion and short answer: one prompt and input per question. */
export function PromptCompletion(props: QuestionRendererProps) {
  return <section className="space-y-3" aria-label={questionRangeLabel(props.group)}>
    <GroupInstructions group={props.group} />
    {props.group.questions.map((question) => {
      const label = typeof question.prompt.label === "string" ? question.prompt.label : "Answer";
      return <p key={question.id} className="text-ink">{label} <CompletionInput question={question} answers={props.answers} onChange={props.onChange} disabled={props.disabled} /></p>;
    })}
  </section>;
}
