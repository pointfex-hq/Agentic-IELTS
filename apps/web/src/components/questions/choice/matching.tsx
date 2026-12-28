"use client";

import type { QuestionType } from "../types";

import { selectChoice, slotChoice } from "./selection";
import type { ChoiceRendererProps } from "./types";

const listTitles: Partial<Record<QuestionType, string>> = {
  matching_headings: "List of headings",
  matching_information: "List of paragraphs",
  matching_features: "List of options",
  matching_sentence_endings: "List of endings",
};

/** Reading matching types: the option list once, then one labelled select per item. */
export function ReadingMatching(props: ChoiceRendererProps) {
  const { group, disabled } = props;
  const options = group.options ?? [];
  const placeholder = group.type === "matching_headings" ? "Choose a heading" : "Choose a letter";
  const listTitleId = "options-" + group.id;
  // A hint only: a reused key stays selectable, because the server applies the scoring rule.
  const isUsed = (key: string, exceptQuestionId?: string) => !group.allow_reuse && group.questions.some(
    ({ id }) => id !== exceptQuestionId && slotChoice(props, id) === key,
  );

  return (
    <fieldset disabled={disabled} className="min-w-0 space-y-4">
      <legend className="font-semibold text-ink">{group.instructions}</legend>
      <div className="rounded-xl border border-line/30 bg-surface p-4">
        <p id={listTitleId} className="mb-2 font-semibold text-ink">{listTitles[group.type] ?? "List of options"}</p>
        <ul aria-labelledby={listTitleId} className="space-y-2">
          {options.map(({ key, text }) => (
            <li key={key} className="flex items-baseline gap-2 text-sm text-ink">
              <strong className="min-w-6 shrink-0 text-brand-strong">{key}</strong>{" "}
              <span className="min-w-0">
                {text}
                {isUsed(key) && <>{" "}<span className="ml-1 rounded bg-slate-100 px-1.5 py-0.5 text-xs text-muted">Used</span></>}
              </span>
            </li>
          ))}
        </ul>
      </div>
      <ol className="space-y-2">
        {group.questions.map((question) => {
          const selectId = "choice-" + question.id;
          return (
            <li key={question.id} className="grid items-center gap-2 rounded-lg border border-line/30 bg-surface p-3 sm:grid-cols-[minmax(0,1fr)_minmax(9rem,1fr)]">
              <label htmlFor={selectId} className="min-w-0 font-medium text-ink">
                {question.number === null ? null : <><span className="mr-1 text-muted">{question.number}.</span>{" "}</>}
                {typeof question.prompt.item === "string" ? question.prompt.item : placeholder}
              </label>
              <select
                id={selectId}
                value={slotChoice(props, question.id)}
                disabled={disabled}
                className="min-h-11 w-full min-w-0 rounded-md border border-line bg-surface px-2 text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:opacity-65"
                onChange={(event) => selectChoice(props, question.id, event.currentTarget.value)}
              >
                <option value="">{placeholder}</option>
                {options.map(({ key, text }) => (
                  <option key={key} value={key}>{key} – {text}{isUsed(key, question.id) ? " (used)" : ""}</option>
                ))}
              </select>
            </li>
          );
        })}
      </ol>
    </fieldset>
  );
}
