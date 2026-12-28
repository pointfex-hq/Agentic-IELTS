"use client";

import { selectChoice, slotChoice } from "./selection";
import type { ChoiceRendererProps } from "./types";

/** Render each Reading statement as an independent, keyboard-operable radio group. */
export function TrueFalse(props: ChoiceRendererProps) {
  const { group, disabled } = props;
  const instructionId = `instructions-${group.id}`;
  return <div className="space-y-4">
    <p id={instructionId} className="text-sm text-muted">{group.instructions}</p>
    {group.questions.map((question) => {
      const value = slotChoice(props, question.id);
      const statement = typeof question.prompt.statement === "string" ? question.prompt.statement : "Choose an answer";
      const numberPrefix = question.number === null ? "" : `Question ${question.number}: `;
      return <fieldset key={question.id} disabled={disabled} aria-describedby={instructionId} className="min-w-0 space-y-3">
        <legend className="font-semibold text-ink">{numberPrefix}{statement}</legend>
        <div className="space-y-2">{(group.options ?? []).map((option) => <label key={option.key} className={"flex min-h-11 items-center gap-3 rounded-lg border px-3 py-2 text-ink " + (
          value === option.key ? "border-brand bg-brand-soft/50" : "border-line/40 bg-surface"
        ) + (disabled ? " cursor-not-allowed opacity-65" : " cursor-pointer hover:border-brand")}>
          <input type="radio" name={`choice-${question.id}`} value={option.key} checked={value === option.key} disabled={disabled}
            className="size-4 shrink-0 accent-brand focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
            onChange={() => selectChoice(props, question.id, option.key)} />
          <span>{option.text}</span>
        </label>)}</div>
        {/* aria-disabled, not disabled, when there is nothing to clear: a disabled button would drop keyboard focus. */}
        <button type="button" aria-label={`${numberPrefix}Clear answer`} disabled={disabled} aria-disabled={disabled || value === ""} onClick={() => selectChoice(props, question.id, "")}
          className="min-h-11 rounded border border-line px-3 text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus aria-disabled:opacity-65">Clear answer</button>
      </fieldset>;
    })}
  </div>;
}
