"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { redirect, useParams } from "next/navigation";
import type { ReactNode } from "react";

import { ScrollRegion } from "@/components/scroll-region";
import { apiClient } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

import { resultQueryOptions } from "./results-query";

type Result = components["schemas"]["Result"];
type QuestionResult = components["schemas"]["QuestionResult"];
type QuestionType = components["schemas"]["QuestionType"];
type ReasonCode = components["schemas"]["ReasonCode"];
type ExamType = NonNullable<Result["exam_type"]>;

const reasonLabels = {
  correct: "Correct",
  blank: "No answer",
  wrong: "Incorrect",
  spelling_near_miss: "Check the spelling",
  plural_mismatch: "Check the singular or plural form",
  exceeds_word_limit: "Over the word limit",
  invalid_option: "Invalid option",
} satisfies Record<ReasonCode, string>;

export const questionTypeLabels = {
  form_completion: "Form completion",
  note_completion: "Note completion",
  table_completion: "Table completion",
  flow_chart_completion: "Flow-chart completion",
  summary_completion: "Summary completion",
  sentence_completion: "Sentence completion",
  short_answer: "Short answer",
  mcq_single: "Multiple choice (single answer)",
  mcq_multi: "Multiple choice (multiple answers)",
  matching: "Matching",
  map_labelling: "Map labelling",
  plan_labelling: "Plan labelling",
  diagram_labelling: "Diagram labelling",
  true_false_not_given: "True, false, not given",
  yes_no_not_given: "Yes, no, not given",
  matching_headings: "Matching headings",
  matching_information: "Matching information",
  matching_features: "Matching features",
  matching_sentence_endings: "Matching sentence endings",
  summary_completion_bank: "Summary completion (word bank)",
  diagram_label_completion: "Diagram label completion",
} satisfies Record<QuestionType, string>;

const examTypeLabels = {
  academic: "Academic Reading",
  general: "General Training Reading",
} satisfies Record<ExamType, string>;

/** Fixed option keys that the session page shows as words (§R2). Other keys are letters or numerals. */
const readingKeyLabels = new Map([
  ["TRUE", "True"],
  ["FALSE", "False"],
  ["YES", "Yes"],
  ["NO", "No"],
  ["NOT_GIVEN", "Not given"],
]);

const percentFormat = new Intl.NumberFormat("en", { maximumFractionDigits: 1 });

const secondaryLink = "inline-flex min-h-11 items-center justify-center rounded-lg border border-line bg-surface px-4 py-2 text-sm font-semibold text-ink hover:bg-slate-50";
const primaryLink = "inline-flex min-h-11 items-center justify-center rounded-lg bg-brand px-4 py-2 text-sm font-semibold text-white hover:bg-brand-strong";

export function ResultsLoading() {
  return (
    <section aria-labelledby="results-heading" className="space-y-4">
      <h1 id="results-heading" className="text-display text-ink">Results</h1>
      <p role="status" className="rounded-xl bg-surface p-6 text-muted">
        Loading results…
      </p>
    </section>
  );
}

export function ResultsRoute() {
  const attemptId = useParams<{ id: string }>()?.id;
  return attemptId ? <ResultsScreen attemptId={attemptId} /> : <ResultsLoading />;
}

export function ResultsScreen({ attemptId }: { attemptId: string }) {
  const query = useQuery(resultQueryOptions(attemptId));

  if (query.isPending) return <ResultsLoading />;

  if (query.isError) {
    return (
      <section aria-labelledby="results-heading" className="space-y-4">
        <h1 id="results-heading" className="text-display text-ink">Results</h1>
        <div className="rounded-xl border border-line/30 bg-surface p-6">
          <p role="alert" className="text-ink">We couldn’t load your results.</p>
          <button
            type="button"
            className={secondaryLink + " mt-4 disabled:opacity-60"}
            onClick={() => void query.refetch()}
            disabled={query.isFetching}
          >
            {query.isFetching ? "Retrying…" : "Try again"}
          </button>
        </div>
      </section>
    );
  }

  const attemptPath = "/attempts/" + encodeURIComponent(attemptId);
  if (query.data === null) redirect(attemptPath);

  return <ResultView result={query.data} attemptId={attemptId} attemptPath={attemptPath} />;
}

/** Questions per section of the attempt. The result has no totals, and Reading passages differ in length. */
function useSectionTotals(attemptId: string, enabled: boolean) {
  const attempt = useQuery({
    queryKey: ["attempt", attemptId],
    enabled,
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/v1/attempts/{id}", { params: { path: { id: attemptId } } });
      if (!data) throw new Error("Attempt unavailable");
      return data;
    },
  });
  return new Map(attempt.data?.sections.map(({ section_no, groups }) => [
    section_no,
    groups.reduce((total, group) => total + group.questions.length, 0),
  ]));
}

function ResultView({ result, attemptId, attemptPath }: { result: Result; attemptId: string; attemptPath: string }) {
  const reading = result.module === "reading";
  const sectionCount = new Set(result.section_scores.map((score) => score.section_no)).size;
  const isFull = result.questions.length === 40 && sectionCount === (reading ? 3 : 4);
  const sectionTotals = useSectionTotals(attemptId, reading && isFull);
  const examLabel = reading && result.exam_type ? " · " + examTypeLabels[result.exam_type] : "";
  const typeAccuracy = result.type_accuracy
    .filter(({ attempted }) => attempted > 0)
    .map((row) => ({ ...row, accuracy: row.correct / row.attempted * 100 }))
    .sort((left, right) => left.accuracy - right.accuracy);
  const weakType = typeAccuracy.find(({ correct, attempted }) => correct < attempted);
  const practicePath = {
    pathname: "/tests",
    query: {
      ...(reading && { module: result.module }),
      ...(weakType && { question_type: weakType.question_type }),
    },
  };

  return (
    <article aria-labelledby="results-heading" className="space-y-8">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <h1 id="results-heading" className="text-display text-ink">{reading ? "Reading" : "Listening"} results</h1>
        <nav aria-label="Result actions" className="flex flex-wrap gap-2">
          <Link className={secondaryLink} href={practicePath}>Practice weak types</Link>
          <Link className={primaryLink} href={attemptPath + "/feedback"}>See explanations</Link>
        </nav>
      </header>

      <section aria-label="Score summary" className="overflow-hidden rounded-2xl border border-line/30 bg-surface shadow-sm">
        <dl className={"grid divide-y divide-line/20 sm:divide-x sm:divide-y-0 " + (isFull ? "sm:grid-cols-3" : "sm:grid-cols-2")}>
          <Metric label="Raw score">
            {result.raw_score}
            <span className="ml-1 text-xl font-medium text-muted">/ {result.questions.length}</span>
          </Metric>
          {isFull && (
            result.band_estimate === null
              ? <Metric label={"Band estimate" + examLabel} emphasis><span className="text-lg">{result.label}</span></Metric>
              : <Metric label={result.label + " band" + examLabel} emphasis>{result.band_estimate.toFixed(1)}</Metric>
          )}
          <Metric label="Accuracy">{percentFormat.format(result.accuracy_percent)}%</Metric>
        </dl>
        {!isFull && <p className="border-t border-line/20 px-6 py-3 text-sm text-muted">{result.label}</p>}
        {reading && isFull && (
          <p className="border-t border-line/20 px-6 py-3 text-sm text-muted">
            Bands are estimates. The marks needed for each band vary slightly between official tests.
          </p>
        )}
      </section>

      {isFull && (
        <>
          <div className="grid items-start gap-5 lg:grid-cols-[1fr_1.4fr]">
            <section aria-labelledby="section-scores-heading" className="rounded-2xl border border-line/30 bg-surface p-5 shadow-sm sm:p-6">
              <h2 id="section-scores-heading" className="text-lg font-bold text-ink">Section scores</h2>
              <dl className="mt-3 divide-y divide-line/20">
                {result.section_scores.map(({ section_no, raw_score }) => {
                  const total = reading ? sectionTotals.get(section_no) : 10;
                  return (
                    <div key={section_no} className="flex items-baseline justify-between gap-3 py-3">
                      <dt className="text-muted">{reading ? "Passage" : "Section"} {section_no}</dt>
                      <dd className="font-semibold text-ink tabular-nums">
                        {raw_score} {total !== undefined && <span className="font-normal text-muted">/ {total}</span>}
                      </dd>
                    </div>
                  );
                })}
              </dl>
            </section>

            <section aria-labelledby="type-accuracy-heading" className="rounded-2xl border border-line/30 bg-surface p-5 shadow-sm sm:p-6">
              <h2 id="type-accuracy-heading" className="text-lg font-bold text-ink">Accuracy by question type</h2>
              <ul className="mt-5 space-y-4">
                {typeAccuracy.map(({ question_type, correct, attempted, accuracy }) => (
                  <li key={question_type} className="space-y-1.5">
                    <div className="flex flex-wrap items-baseline justify-between gap-x-3 text-sm">
                      <span className="font-medium text-ink">{questionTypeLabels[question_type]}</span>
                      <span className="text-muted tabular-nums">{correct} / {attempted} · {percentFormat.format(accuracy)}%</span>
                    </div>
                    <progress
                      aria-label={questionTypeLabels[question_type] + " accuracy"}
                      className="block h-2 w-full appearance-none overflow-hidden rounded-full bg-brand-soft [&::-moz-progress-bar]:bg-brand [&::-webkit-progress-bar]:bg-brand-soft [&::-webkit-progress-value]:rounded-full [&::-webkit-progress-value]:bg-brand"
                      max={100}
                      value={accuracy}
                    />
                  </li>
                ))}
              </ul>
            </section>
          </div>

          <section aria-labelledby="question-review-heading" className="rounded-2xl border border-line/30 bg-surface shadow-sm">
            <h2 id="question-review-heading" className="px-5 py-5 text-lg font-bold text-ink sm:px-6">Question review</h2>
            <QuestionTable questions={result.questions} feedbackPath={reading ? attemptPath + "/feedback" : undefined} />
          </section>
        </>
      )}
    </article>
  );
}

function Metric({ label, emphasis = false, children }: { label: string; emphasis?: boolean; children: ReactNode }) {
  return (
    <div className={"p-6 " + (emphasis ? "bg-brand-soft/55" : "")}>
      <dt className="text-sm font-semibold text-muted">{label}</dt>
      <dd className="mt-2 text-3xl font-bold text-ink tabular-nums">{children}</dd>
    </div>
  );
}

/** `feedbackPath` is set for Reading only: it adds the explanation links and the Reading option names. */
function QuestionTable({ questions, feedbackPath }: { questions: QuestionResult[]; feedbackPath?: string }) {
  const optionText = (key: string) => (feedbackPath && readingKeyLabels.get(key)) || key;
  return (
    <ScrollRegion label="Question review table" className="rounded-b-2xl">
      <table className="w-full min-w-[34rem] border-collapse text-left text-sm">
        <caption className="sr-only">Answers and grading results by question</caption>
        <thead className="border-y border-line/20 bg-slate-50 text-muted">
          <tr>
            <th scope="col" className="px-5 py-3 sm:px-6">Question</th>
            <th scope="col" className="px-3 py-3">Your answer</th>
            <th scope="col" className="px-3 py-3">Correct answer</th>
            <th scope="col" className="px-3 py-3">Result</th>
            {feedbackPath && <th scope="col" className="px-3 py-3">Explanation</th>}
          </tr>
        </thead>
        <tbody className="divide-y divide-line/20">
          {questions.map(({ question_id, response, correct_answer, is_correct, reason_code }, index) => {
            const answer = response === null ? null : "text" in response ? response.text : optionText(response.choice);
            const correct = Array.isArray(correct_answer) ? correct_answer.map(optionText).join(", ") : optionText(correct_answer);
            const icon = is_correct ? "✓" : reason_code === "blank" ? "–" : "×";
            return (
              <tr key={question_id}>
                <th scope="row" className="px-5 py-3 font-semibold text-muted tabular-nums sm:px-6">{index + 1}</th>
                <td className="px-3 py-3 wrap-anywhere text-ink">{answer?.trim() ? answer : <span className="text-muted">Unanswered</span>}</td>
                <td className="px-3 py-3 wrap-anywhere text-ink">{correct}</td>
                <td className="px-3 py-3">
                  <span className={"inline-flex items-baseline gap-1.5 rounded-md px-2 py-1 font-medium " + (
                    is_correct ? "bg-brand-soft text-brand-strong" : "bg-slate-100 text-ink"
                  )}>
                    <span aria-hidden="true">{icon}</span>
                    {reasonLabels[reason_code]}
                  </span>
                </td>
                {feedbackPath && (
                  <td className="px-3 py-3">
                    {/* The feedback page gives each question the id `question-<question_id>`. */}
                    <Link
                      href={feedbackPath + "#question-" + question_id}
                      className="inline-flex min-h-11 items-center font-semibold text-brand underline underline-offset-2 hover:text-brand-strong"
                    >
                      Explanation<span className="sr-only"> for question {index + 1}</span>
                    </Link>
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </ScrollRegion>
  );
}
