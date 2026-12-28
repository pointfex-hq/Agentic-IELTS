import type { Answer, Question } from "@/components/questions/types";
import type { components } from "@/lib/api/schema";
import { hasAnswer } from "@/lib/session/session-logic";

type AttemptSection = components["schemas"]["AttemptSection"];

export function Navigator({ sections, answers, flagged, onSelect }: {
  sections: AttemptSection[];
  answers: Readonly<Partial<Record<string, Answer>>>;
  flagged: ReadonlySet<string>;
  onSelect: (sectionNo: number, question: Question) => void;
}) {
  return <nav aria-label="Question navigator" className="space-y-2">
    {sections.map((section) => <div key={section.section_no} role="group" aria-label={`Passage ${section.section_no} questions`} className="flex flex-wrap items-center gap-2">
      <span aria-hidden="true" className="w-20 text-sm text-muted">Passage {section.section_no}</span>
      {section.groups.flatMap((group) => group.questions).map((question) => {
        const answered = hasAnswer(answers[question.id]);
        const isFlagged = flagged.has(question.id);
        return <button key={question.id} type="button" onClick={() => onSelect(section.section_no, question)}
          aria-label={`Question ${question.number ?? "?"}, ${answered ? "answered" : "unanswered"}${isFlagged ? ", flagged" : ""}`}
          className={"min-w-11 rounded border px-2 py-1 text-sm " + (answered ? "border-brand-strong bg-brand-soft font-bold text-brand-strong underline" : "border-line bg-surface text-muted") + (isFlagged ? " ring-2 ring-amber-700" : "")}>
          {question.number ?? "?"}{isFlagged && " ⚑"}
        </button>;
      })}
    </div>)}
  </nav>;
}

/**
 * Scroll to a question and focus its input, whichever renderer drew it. Every renderer ends the
 * `id` or `name` of a question's input with the question id. Where one set of inputs serves
 * several questions (choose TWO letters) or there is no input yet, the question group is the target.
 */
export function goToQuestion(container: HTMLElement, question: Question) {
  const group = [...container.querySelectorAll<HTMLElement>("[data-question-ids]")]
    .find((element) => element.dataset.questionIds?.split(" ").includes(question.id));
  if (!group) return;
  const inputs = [...group.querySelectorAll<HTMLInputElement>("input, select, textarea")];
  const own = inputs.filter(({ id, name }) => id.endsWith(question.id) || name.endsWith(question.id));
  const input = own.find(({ checked }) => checked) ?? own[0] ?? inputs.find(({ disabled }) => !disabled);
  input?.focus({ preventScroll: true });

  const target = own[0] ?? group;
  const pane = group.parentElement;
  if (pane && pane.scrollHeight > pane.clientHeight) {
    // Side by side: the pane scrolls, and the page moves only as far as needed to show the pane.
    const above = own.length ? pane.clientHeight / 2 : 16;
    pane.scrollTop += target.getBoundingClientRect().top - pane.getBoundingClientRect().top - above;
    pane.scrollIntoView({ block: "nearest" });
  } else {
    target.scrollIntoView({ block: own.length ? "center" : "start" });
  }
}
