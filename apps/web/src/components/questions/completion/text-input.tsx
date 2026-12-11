"use client";

import { textAnswer, trimmedTextAnswer, type QuestionRendererProps } from "../types";

export function QuestionBadge({ number }: { number: number | null }) {
  return <span className="inline-flex min-w-7 items-center justify-center rounded-full bg-brand-soft px-2 py-1 text-sm font-bold text-ink">{number ?? "?"}</span>;
}

export function CompletionInput({ question, value, onChange, disabled }: QuestionRendererProps) {
  const number = question.number ?? "unlisted";
  const label = typeof question.prompt.label === "string" ? question.prompt.label : "answer";
  const inputId = `answer-${question.id}`;

  return (
    <span className="inline-flex items-center gap-2 align-middle">
      <QuestionBadge number={question.number} />
      <label className="sr-only" htmlFor={inputId}>Question {number}: {label}</label>
      <input
        id={inputId}
        aria-label={`Question ${number}: ${label}`}
        className="min-w-32 rounded border border-line bg-surface px-2 py-1 text-ink"
        disabled={disabled}
        maxLength={200}
        value={value?.text ?? ""}
        autoCapitalize="none"
        autoCorrect="off"
        spellCheck={false}
        onChange={(event) => onChange(textAnswer(event.target.value))}
        onBlur={(event) => onChange(trimmedTextAnswer(event.target.value))}
      />
    </span>
  );
}
