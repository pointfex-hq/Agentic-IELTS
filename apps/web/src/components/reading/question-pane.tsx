import { QuestionRenderer } from "@/components/questions/registry";
import type { QuestionRendererProps } from "@/components/questions/types";
import type { components } from "@/lib/api/schema";

// TODO(R-31/R-32/R-33/R-45): these placeholder renderers do not yet show instructions.
const placeholderTypes: ReadonlyArray<components["schemas"]["QuestionType"]> = [
  "true_false_not_given", "yes_no_not_given", "matching_headings", "matching_information",
  "matching_features", "matching_sentence_endings", "summary_completion_bank", "diagram_label_completion",
];

export function QuestionPane({ section, answers, onChange, disabled }: { section: components["schemas"]["AttemptSection"] } & Pick<QuestionRendererProps, "answers" | "onChange" | "disabled">) {
  return <section aria-label="Questions" className="min-w-0 overflow-y-auto rounded border border-line p-4 min-[900px]:max-h-[70vh]">
    <p>{section.instructions}</p>
    {section.groups.map((group) => <div key={group.id} className="mt-4">{placeholderTypes.includes(group.type) && <p>{group.instructions}</p>}<QuestionRenderer group={group} answers={answers} onChange={onChange} disabled={disabled} /></div>)}
  </section>;
}
