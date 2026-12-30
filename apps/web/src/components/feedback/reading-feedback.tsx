"use client";

import type { UseQueryResult } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef, useState, useSyncExternalStore } from "react";

import { PassagePane } from "@/components/reading/passage-pane";
import type { components } from "@/lib/api/schema";

type Schemas = components["schemas"];
type QuestionResult = Schemas["QuestionResult"];
type Group = Schemas["GroupPublic"];

const NOT_IN_PASSAGE = "Nothing in the passage says this.";

const tagLabels = {
  spelling: "Spelling",
  plural: "Singular or plural",
  word_limit: "Word limit",
  number_confusion: "Number confusion",
  blank: "No answer",
  distractor_trap: "Distractor trap",
  paraphrase_miss: "Missed paraphrase",
  missed_signpost: "Missed signpost",
  tfng_confusion: "Not given confusion",
  main_idea_miss: "Missed main idea",
  other: "Other",
} satisfies Record<Schemas["ErrorTag"], string>;

/** Types whose option text already says everything the key does ("Not given", "Paragraph B"). */
const selfNamedOptions: readonly Schemas["QuestionType"][] = ["true_false_not_given", "yes_no_not_given", "matching_information"];

function optionText(key: string, group: Group | undefined) {
  const option = group?.options?.find((candidate) => candidate.key === key);
  if (!group || !option) return key;
  return selfNamedOptions.includes(group.type) ? option.text : `${key}. ${option.text}`;
}

function responseText(response: QuestionResult["response"], group: Group | undefined) {
  const answer = !response ? "" : "text" in response ? response.text : optionText(response.choice, group);
  return answer.trim() || "No answer";
}

const correctText = (answer: QuestionResult["correct_answer"], group: Group | undefined) =>
  (Array.isArray(answer) ? answer : [answer]).map((key) => optionText(key, group)).join(", ");

/** The rule tag for Not given is reserved for mistakes involving that option (§R10). */
function mistakeLabel(tag: Schemas["ErrorTag"], row: QuestionResult, group: Group | undefined) {
  if (tag === "other" && group?.type === "true_false_not_given" && row.reason_code === "wrong") {
    const choice = row.response && "choice" in row.response ? row.response.choice.toUpperCase() : "";
    if ((choice === "TRUE" && row.correct_answer === "FALSE") || (choice === "FALSE" && row.correct_answer === "TRUE")) {
      return "True/False mix-up";
    }
  }
  return tagLabels[tag];
}

const promptText = (prompt: Record<string, unknown> = {}) =>
  [prompt.label, prompt.stem, prompt.item, prompt.statement].find((value): value is string => typeof value === "string");

/** The fallback explanations are in English in both languages, so the text itself decides. */
const textLang = (text: string) => (/[\u0980-\u09ff]/.test(text) ? "bn" : "en");

function textEvidence({ evidence }: QuestionResult) {
  return "paragraph" in evidence ? evidence : undefined;
}

const cardId = (questionId: string) => `question-${questionId}`; // the results page links to it
const showButtonId = (questionId: string) => `show-${questionId}`;

function onHashChange(notify: () => void) {
  window.addEventListener("hashchange", notify);
  return () => window.removeEventListener("hashchange", notify);
}

/** Reading feedback: the passage with the evidence marked on the left, a card for every question on the right. */
export function ReadingFeedback({ attempt, result, feedback }: {
  attempt: Schemas["AttemptState"];
  result: Schemas["Result"];
  feedback: UseQueryResult<Schemas["Feedback"]>;
}) {
  const hash = useSyncExternalStore(onHashChange, () => window.location.hash, () => "");
  // A new object for every click, so a second click on the same card scrolls to the evidence again.
  const [chosen, setChosen] = useState<{ id: string }>();
  const evidenceRef = useRef<HTMLElement>(null);
  const evidencePaneRef = useRef<HTMLElement>(null);

  useEffect(() => {
    if (chosen) {
      const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
      evidencePaneRef.current?.focus({ preventScroll: true });
      (evidenceRef.current ?? evidencePaneRef.current)?.scrollIntoView({ behavior: still ? "auto" : "smooth", block: "nearest" });
      return;
    }
    const card = hash.startsWith("#question-") ? document.getElementById(hash.slice(1)) : null;
    if (!card) return;
    // Both jump at once: a smooth scroll of the passage would fight with the scroll to the card.
    evidenceRef.current?.scrollIntoView({ block: "center" });
    card.scrollIntoView({ block: "start" });
    card.focus({ preventScroll: true });
  }, [chosen, hash]);

  const places = new Map(attempt.sections.flatMap((section) => section.groups.flatMap((group) =>
    group.questions.map((question) => [question.id, { section, group, question }] as const))));
  const explanations = new Map(feedback.data?.items.map((item) => [item.question_id, item.explanation]));
  const pending = feedback.isPending || feedback.data?.status === "pending";
  const selectedId = chosen?.id ?? hash.replace("#question-", "");
  const selected = result.questions.find((row) => row.question_id === selectedId);
  const section = selected && places.get(selected.question_id)?.section;
  const evidence = selected && textEvidence(selected);

  return (
    <>
      {pending && <p role="status" className="rounded-xl bg-slate-100 p-5">Preparing your explanations…</p>}
      {!feedback.data && feedback.isError && (
        <div className="rounded-xl border border-line/30 bg-surface p-5">
          <p role="alert">We couldn’t load the explanations.</p>
          <button
            type="button"
            disabled={feedback.isFetching}
            onClick={() => void feedback.refetch()}
            className="mt-3 rounded border border-line px-3 py-2 font-semibold disabled:opacity-60"
          >
            {feedback.isFetching ? "Retrying…" : "Try again"}
          </button>
        </div>
      )}
      <div className="grid gap-6 min-[900px]:grid-cols-2">
        <aside
          ref={evidencePaneRef}
          tabIndex={-1}
          aria-label="Evidence"
          className="min-w-0 space-y-3 self-start min-[900px]:sticky min-[900px]:top-4"
        >
          {selected ? (
            <>
              {evidence?.role === "anchor" && <p>{NOT_IN_PASSAGE} The closest sentence is highlighted.</p>}
              <PassagePane key={section?.section_no} passage={section?.passage} highlight={evidence} highlightRef={evidenceRef} />
              <button
                type="button"
                onClick={() => document.getElementById(showButtonId(selected.question_id))?.focus()}
                className="sticky bottom-2 rounded border border-line bg-surface px-3 py-2 font-semibold"
              >
                Back to the answer
              </button>
            </>
          ) : (
            <p className="rounded-xl border border-line/30 p-5 text-muted">Choose an answer to see its evidence in the passage.</p>
          )}
        </aside>
        <section className="min-w-0 space-y-3" aria-label="Answers" aria-busy={feedback.isPlaceholderData}>
          {result.questions.map((row, index) => {
            const place = places.get(row.question_id);
            const explanation = explanations.get(row.question_id);
            return (
              <AnswerCard
                key={row.question_id}
                row={row}
                number={place?.question.number ?? index + 1}
                prompt={promptText(place?.question.prompt)}
                group={place?.group}
                selected={row === selected}
                onShow={() => setChosen({ id: row.question_id })}
              >
                {row.is_correct ? null : explanation ? (
                  <ExplanationText
                    explanation={explanation}
                    label={mistakeLabel(explanation.error_tag, row, place?.group)}
                    switching={feedback.isPlaceholderData}
                  />
                ) : pending ? <ExplanationSkeleton /> : (
                  <p className="mt-3 text-muted">We could not prepare an explanation for this answer.</p>
                )}
              </AnswerCard>
            );
          })}
        </section>
      </div>
    </>
  );
}

function AnswerCard({ row, number, prompt, group, selected, onShow, children }: {
  row: QuestionResult;
  number: number;
  prompt: string | undefined;
  group: Group | undefined;
  selected: boolean;
  onShow: () => void;
  children: ReactNode;
}) {
  const headingId = `heading-${row.question_id}`;
  const notInPassage = textEvidence(row)?.role === "anchor";
  return (
    <article
      id={cardId(row.question_id)}
      tabIndex={-1}
      aria-labelledby={headingId}
      className={"rounded-xl border bg-surface p-5 wrap-anywhere " + (selected ? "border-brand ring-1 ring-brand" : "border-line/30")}
    >
      <h2 id={headingId} className="font-bold">Question {number}{prompt && `: ${prompt}`}</h2>
      <p className="mt-2 text-sm font-semibold">
        <span aria-hidden="true">{row.is_correct ? "✓" : "×"}</span> {row.is_correct ? "Correct" : "Incorrect"}
      </p>
      <p className="mt-2 text-sm"><span className="text-muted">Your answer: </span>{responseText(row.response, group)}</p>
      <p className="text-sm"><span className="text-muted">Correct answer: </span>{correctText(row.correct_answer, group)}</p>
      {children}
      {notInPassage && <p className="mt-3 text-sm">{NOT_IN_PASSAGE}</p>}
      <button
        id={showButtonId(row.question_id)}
        type="button"
        aria-pressed={selected}
        aria-describedby={headingId}
        onClick={onShow}
        className="mt-4 rounded border border-line px-3 py-2 font-semibold"
      >
        {notInPassage ? "Show the closest sentence" : "Show in the passage"}
      </button>
    </article>
  );
}

function ExplanationText({ explanation, label, switching }: {
  label: string;
  explanation: NonNullable<Schemas["FeedbackItem"]["explanation"]>;
  switching: boolean;
}) {
  return (
    <div lang={textLang(explanation.why_wrong)} className={switching ? "opacity-60" : undefined}>
      <span lang="en" className="mt-3 inline-block rounded bg-brand-soft px-2 py-1 text-sm">{label}</span>
      <p className="mt-3">{explanation.why_wrong}</p>
      <p className="mt-2 text-sm text-muted">
        {"where_in_passage" in explanation ? explanation.where_in_passage : explanation.where_in_audio}
      </p>
      <p className="mt-2 text-sm"><span lang="en" className="font-semibold">Tip: </span>{explanation.tip}</p>
    </div>
  );
}

function ExplanationSkeleton() {
  return (
    <div className="mt-3 space-y-2">
      <p className="text-muted">Explanation is being prepared.</p>
      <div aria-hidden="true" className="h-4 animate-pulse rounded bg-slate-100" />
      <div aria-hidden="true" className="h-4 w-2/3 animate-pulse rounded bg-slate-100" />
    </div>
  );
}
