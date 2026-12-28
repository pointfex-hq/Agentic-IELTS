import { QuestionRenderer } from "@/components/questions/registry";
import type { QuestionRendererProps } from "@/components/questions/types";
import type { components } from "@/lib/api/schema";

// TODO(R-31/R-32/R-33/R-45): these placeholder renderers do not yet show instructions.
const placeholderTypes: ReadonlyArray<components["schemas"]["QuestionType"]> = [
  "true_false_not_given", "yes_no_not_given", "matching_headings", "matching_information",
  "matching_features", "matching_sentence_endings", "summary_completion_bank", "diagram_label_completion",
];

type Props = { section: components["schemas"]["AttemptSection"]; flagged?: ReadonlySet<string>; onToggleFlag?: (questionId: string) => void }
  & Pick<QuestionRendererProps, "answers" | "onChange" | "disabled">;

export function QuestionPane({ section, answers, onChange, disabled, flagged, onToggleFlag }: Props) {
  return <section aria-label="Questions" className="min-w-0 overflow-y-auto rounded border border-line p-4 min-[900px]:max-h-[70vh]">
    <p>{section.instructions}</p>
    {section.groups.map((group) => <div key={group.id} data-question-ids={group.questions.map(({ id }) => id).join(" ")} className="mt-4 scroll-mt-4">
      {placeholderTypes.includes(group.type) && <p>{group.instructions}</p>}
      <QuestionRenderer group={group} answers={answers} onChange={onChange} disabled={disabled} />
      {onToggleFlag && <div role="group" aria-label="Flag for review" className="mt-3 flex flex-wrap items-center gap-2 text-sm text-muted">
        <span aria-hidden="true">Flag for review:</span>
        {group.questions.map(({ id, number }) => <button key={id} type="button" aria-pressed={flagged?.has(id) ?? false} aria-label={`Flag question ${number ?? "?"}`} onClick={() => onToggleFlag(id)}
          className="min-w-11 rounded border border-line px-2 py-1 aria-pressed:border-amber-700 aria-pressed:bg-amber-100 aria-pressed:font-bold aria-pressed:text-amber-950">{number ?? "?"}{flagged?.has(id) && " ⚑"}</button>)}
      </div>}
    </div>)}
  </section>;
}
