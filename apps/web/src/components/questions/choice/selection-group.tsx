"use client";

import { selectChoice, slotChoice } from "./selection";
import type { ChoiceRendererProps } from "./types";

export function ChoiceSelectionGroup(props: ChoiceRendererProps) {
  const { group, disabled } = props;
  const options = group.options ?? [];
  const markUsed = group.type === "matching" && !group.allow_reuse;
  const usedBy = new Map<string, Set<string>>();
  if (markUsed) {
    for (const { id } of group.questions) {
      const key = slotChoice(props, id);
      if (key === undefined) continue;
      const questions = usedBy.get(key) ?? new Set<string>();
      questions.add(id);
      usedBy.set(key, questions);
    }
  }

  return (
    <fieldset disabled={disabled} className="min-w-0 space-y-4">
      <legend className="font-semibold text-ink">{group.instructions}</legend>
      <dl className="grid gap-x-4 gap-y-2 rounded-xl border border-line/30 bg-surface p-4 sm:grid-cols-2" aria-label="Letter options">
        {options.map(({ key, text }) => (
          <div key={key} className="flex items-baseline gap-2 text-sm">
            <dt className="shrink-0 font-bold text-brand-strong">{key}</dt>
            <dd className="text-ink">
              {text}
              {usedBy.has(key) && <span className="ml-2 rounded bg-slate-100 px-1.5 py-0.5 text-xs text-muted">Used</span>}
            </dd>
          </div>
        ))}
      </dl>
      <ol className="space-y-2">
        {group.questions.map((question) => {
          const item = typeof question.prompt.item === "string" ? question.prompt.item : "Choose a letter";
          const id = "choice-" + question.id;
          return (
            <li key={question.id} className="grid items-center gap-2 rounded-lg border border-line/30 bg-surface p-3 sm:grid-cols-[minmax(0,1fr)_minmax(9rem,1fr)]">
              <label htmlFor={id} className="font-medium text-ink">
                {question.number === null ? null : <span className="mr-2 text-muted">{question.number}.</span>}
                {item}
              </label>
              <select
                id={id}
                value={slotChoice(props, question.id) ?? ""}
                disabled={disabled}
                className="min-h-11 min-w-0 w-full rounded-md border border-line bg-surface px-2 text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:opacity-65"
                onChange={(event) => {
                  if (disabled) return;
                  const key = event.currentTarget.value;
                  if (key === "") props.onChange(undefined, question.id);
                  else selectChoice(props, question.id, key);
                }}
              >
                <option value="">Choose a letter</option>
                {options.map(({ key, text }) => {
                  const users = usedBy.get(key);
                  const usedElsewhere = users && (users.size > 1 || !users.has(question.id));
                  return <option key={key} value={key}>{key} – {text}{usedElsewhere ? " (used)" : ""}</option>;
                })}
              </select>
            </li>
          );
        })}
      </ol>
    </fieldset>
  );
}
