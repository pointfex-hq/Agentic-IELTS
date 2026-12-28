"use client";

import { GroupInstructions } from "../completion/group-instructions";
import { TemplateContent } from "../completion/template";
import { QuestionBadge } from "../completion/text-input";
import { questionRangeLabel, type Question } from "../types";

import { selectChoice, slotChoice } from "./selection";
import type { ChoiceRendererProps } from "./types";

/** Summary completion from a word bank: the bank once, then the template with a select in every gap. */
export function BankCompletion(props: ChoiceRendererProps) {
  const { group, disabled } = props;
  const options = group.options ?? [];
  const usedElsewhere = (key: string, questionId?: string) => !group.allow_reuse
    && group.questions.some(({ id }) => id !== questionId && slotChoice(props, id) === key);

  const renderSlot = (question: Question) => {
    const label = typeof question.prompt.label === "string" ? question.prompt.label : "answer";
    return (
      <span className="my-1 inline-flex max-w-full items-center gap-2 align-middle">
        <QuestionBadge number={question.number} />
        <select
          id={"choice-" + question.id}
          aria-label={`Question ${question.number ?? "unlisted"}: ${label}`}
          value={slotChoice(props, question.id)}
          disabled={disabled}
          className="w-48 max-w-full min-w-0 rounded border border-line bg-surface px-2 py-1 text-ink disabled:opacity-65"
          onChange={(event) => selectChoice(props, question.id, event.currentTarget.value)}
        >
          <option value="">Choose a word</option>
          {options.map(({ key, text }) => (
            <option key={key} value={key}>{key} – {text}{usedElsewhere(key, question.id) ? " (used)" : ""}</option>
          ))}
        </select>
      </span>
    );
  };

  return (
    <section className="min-w-0 space-y-3" aria-label={questionRangeLabel(group)}>
      <GroupInstructions group={group} />
      <dl className="flex flex-wrap gap-x-6 gap-y-2 rounded-xl border border-line/30 bg-surface p-4" aria-label="Word bank">
        {options.map(({ key, text }) => (
          <div key={key} className="flex items-baseline gap-2 text-sm">
            <dt className="shrink-0 font-bold text-brand-strong">{key}</dt>
            <dd className="text-ink">
              {text}
              {usedElsewhere(key) && <span className="ml-2 rounded bg-slate-100 px-1.5 py-0.5 text-xs text-muted">Used</span>}
            </dd>
          </div>
        ))}
      </dl>
      <TemplateContent {...props} renderSlot={renderSlot} />
    </section>
  );
}
