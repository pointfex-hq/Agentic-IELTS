"use client";

import type { Question } from "../types";

import { selectChoice, selectedChoices, selectionLimit, slotChoice, toggleChoice } from "./selection";
import type { ChoiceOption, ChoiceRendererProps } from "./types";

function OptionInput({
  option, type, name, checked, disabled, onChange,
}: {
  option: ChoiceOption;
  type: "checkbox" | "radio";
  name: string;
  checked: boolean;
  disabled: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label className={"flex min-h-11 items-center gap-3 rounded-lg border px-3 py-2 " + (
      checked ? "border-brand bg-brand-soft/50" : "border-line/40 bg-surface"
    ) + (disabled ? " cursor-not-allowed opacity-65" : " cursor-pointer hover:border-brand")}>
      <input
        type={type}
        name={name}
        value={option.key}
        checked={checked}
        disabled={disabled}
        className="size-4 shrink-0 accent-brand focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        onChange={(event) => onChange(event.currentTarget.checked)}
      />
      <span className="min-w-0 text-ink"><strong className="mr-2 font-semibold">{option.key}.</strong>{option.text}</span>
    </label>
  );
}

function stem(question: Question | undefined) {
  const value = question?.prompt.stem;
  return typeof value === "string" && value.trim() ? value : "Choose an answer";
}

export function SingleChoice(props: ChoiceRendererProps) {
  const { group, disabled } = props;
  const instructionId = "instructions-" + group.id;
  return (
    <div className="space-y-4">
      <p id={instructionId} className="text-sm text-muted">{group.instructions}</p>
      {group.questions.map((question) => (
        <fieldset key={question.id} disabled={disabled} aria-describedby={instructionId} className="min-w-0 space-y-3">
          <legend className="font-semibold text-ink">
            {question.number === null ? null : "Question " + question.number + ": "}{stem(question)}
          </legend>
          <div className="space-y-2">
            {(group.options ?? []).map((option) => (
              <OptionInput
                key={option.key}
                option={option}
                type="radio"
                name={"choice-" + question.id}
                checked={slotChoice(props, question.id) === option.key}
                disabled={disabled}
                onChange={(checked) => {
                  if (checked) selectChoice(props, question.id, option.key);
                }}
              />
            ))}
          </div>
        </fieldset>
      ))}
    </div>
  );
}

export function MultiChoice(props: ChoiceRendererProps) {
  const { group, disabled } = props;
  const selected = selectedChoices(props);
  const limit = selectionLimit(props);
  const instructionId = "instructions-" + group.id;
  return (
    <fieldset disabled={disabled} aria-describedby={instructionId} className="min-w-0 space-y-3">
      <legend className="font-semibold text-ink">{stem(group.questions[0])}</legend>
      <div id={instructionId} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 text-sm text-muted">
        <p>{group.instructions}</p>
        <p role="status" className="tabular-nums">{selected.size} / {limit} selected</p>
      </div>
      <div className="space-y-2">
        {(group.options ?? []).map((option) => {
          const checked = selected.has(option.key);
          return (
            <OptionInput
              key={option.key}
              option={option}
              type="checkbox"
              name={"choices-" + group.id}
              checked={checked}
              disabled={disabled || (!checked && selected.size >= limit)}
              onChange={(checked) => toggleChoice(props, option.key, checked)}
            />
          );
        })}
      </div>
    </fieldset>
  );
}
