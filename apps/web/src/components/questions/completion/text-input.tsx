"use client";

import { textAnswer, textValue, type Question, type QuestionRendererProps } from "../types";

export function QuestionBadge({ number }: { number: number | null }) {
  return <span className="inline-flex min-w-7 items-center justify-center rounded-full bg-brand-soft px-2 py-1 text-sm font-bold text-ink">{number ?? "?"}</span>;
}

type CompletionInputProps = Pick<QuestionRendererProps, "answers" | "onChange" | "disabled"> & { question: Question };

export function CompletionInput({ question, answers, onChange, disabled }: CompletionInputProps) {
  const number = question.number ?? "unlisted";
  const label = typeof question.prompt.label === "string" ? question.prompt.label : "answer";
  const inputId = `answer-${question.id}`;

  return (
    <span className="inline-flex max-w-full items-center gap-2 align-middle">
      <QuestionBadge number={question.number} />
      <label className="sr-only" htmlFor={inputId}>Question {number}: {label}</label>
      <input
        id={inputId}
        aria-label={`Question ${number}: ${label}`}
        className="w-56 max-w-full min-w-32 rounded border border-line bg-surface px-2 py-1 text-ink"
        disabled={disabled}
        maxLength={200}
        value={textValue(answers[question.id])}
        autoCapitalize="none"
        autoCorrect="off"
        spellCheck={false}
        onChange={(event) => onChange(question.id, textAnswer(event.target.value))}
        onBlur={(event) => {
          const trimmed = event.target.value.trim();
          if (trimmed !== event.target.value) onChange(question.id, textAnswer(trimmed));
        }}
      />
    </span>
  );
}
