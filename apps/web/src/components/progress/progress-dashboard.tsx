"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { questionTypeLabels } from "@/components/results/results-screen";

import { AccuracyChart, ErrorTagsChart, HistoryChart } from "./progress-charts";
import { type ProgressModule, progressQuery, recommendationsQuery } from "./progress-query";

const card = "rounded-2xl border border-line/30 bg-surface p-6";
const primaryAction = "inline-flex min-h-11 w-fit items-center rounded-lg bg-brand px-4 py-2 text-sm font-semibold text-white hover:bg-brand-strong";
const retryAction = "rounded-lg border border-line px-4 py-2 text-sm font-semibold text-ink hover:bg-slate-50 disabled:opacity-60";

const moduleLabels = { listening: "Listening", reading: "Reading" };

function catalogUrl(module: ProgressModule) {
  return module === "reading" ? "/tests?module=reading" : "/tests";
}

function PracticeRecommendations({ module }: { module: ProgressModule }) {
  const query = useQuery(recommendationsQuery(module));
  if (query.isPending || (query.isSuccess && query.data.length === 0)) return null;

  return (
    <section className="space-y-3" aria-labelledby="progress-recommendations">
      <h2 id="progress-recommendations" className="text-lg font-semibold text-ink">Recommended practice</h2>
      {query.isError ? (
        <div className={card + " space-y-3"}>
          <p role="alert" className="text-muted">We couldn’t load your recommendations.</p>
          <button type="button" className={retryAction} disabled={query.isFetching} onClick={() => void query.refetch()}>
            {query.isFetching ? "Retrying…" : "Try recommendations again"}
          </button>
        </div>
      ) : (
        <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {query.data.map((recommendation, index) => {
            const label = questionTypeLabels[recommendation.question_type];
            return (
              <li key={recommendation.question_type + ":" + index} className={card + " flex flex-col items-start gap-3"}>
                <h3 className="font-semibold text-ink">{label}</h3>
                {recommendation.tip && <p className="text-sm text-muted">{recommendation.tip}</p>}
                <Link href={catalogUrl(module)} className={primaryAction + " mt-auto"}>
                  Browse practice tests
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

export function ProgressLoading() {
  return (
    <section aria-labelledby="progress-heading" className="space-y-6">
      <h1 id="progress-heading" className="text-display text-ink">Your progress</h1>
      <p role="status" className={card + " text-muted"}>Loading your progress…</p>
    </section>
  );
}

export function ProgressDashboard() {
  const requested = useSearchParams()?.get("module");
  const selected = requested === "reading" || requested === "listening" ? requested : null;
  // The main navigation links to /progress. Only that view needs both histories.
  const listening = useQuery({ ...progressQuery("listening"), enabled: selected !== "reading" });
  const reading = useQuery({ ...progressQuery("reading"), enabled: selected !== "listening" });
  if (!selected && (listening.isPending || reading.isPending)) return <ProgressLoading />;

  // The API orders each history by submission time, newest first.
  const lastReading = reading.data?.history[0]?.submitted_at;
  const lastListening = listening.data?.history[0]?.submitted_at;
  const readingFirst = lastReading && (!lastListening || Date.parse(lastReading) > Date.parse(lastListening));
  const active = selected ?? (readingFirst ? "reading" : "listening");
  const query = active === "reading" ? reading : listening;
  const progress = query.data;
  const accuracy = progress?.type_accuracy.length ? progress.type_accuracy : progress?.recent_type_accuracy ?? [];
  const hasProgress = Boolean(progress && (progress.history.length || accuracy.length || Object.keys(progress.error_tags).length));

  return (
    <section aria-labelledby="progress-heading" className="space-y-6">
      <h1 id="progress-heading" className="text-display text-ink">Your {moduleLabels[active]} progress</h1>
      <nav aria-label="Module" className="flex flex-wrap gap-2">
        {(["listening", "reading"] as const).map((module) => (
          <Link
            key={module}
            href={`/progress?module=${module}`}
            scroll={false}
            aria-current={module === active ? "true" : undefined}
            className={"inline-flex min-h-11 items-center rounded-lg border px-4 text-sm font-semibold " +
              (module === active ? "border-brand bg-brand text-white" : "border-line bg-surface text-ink hover:bg-slate-50")}
          >
            {moduleLabels[module]}
          </Link>
        ))}
      </nav>
      {query.isPending ? (
        <p role="status" className={card + " text-muted"}>Loading your progress…</p>
      ) : query.isError ? (
        <div className={card + " space-y-3"}>
          <p role="alert" className="text-ink">We couldn’t load your progress.</p>
          <button type="button" className={retryAction} disabled={query.isFetching} onClick={() => void query.refetch()}>
            {query.isFetching ? "Retrying…" : "Try again"}
          </button>
        </div>
      ) : progress && (
        <>
          {hasProgress ? (
            <>
              <HistoryChart history={progress.history} module={active} />
              <div className="grid gap-4 lg:grid-cols-2">
                <AccuracyChart rows={accuracy} recent={progress.type_accuracy.length === 0 && accuracy.length > 0} />
                <ErrorTagsChart tags={progress.error_tags} />
              </div>
            </>
          ) : (
            <div className={card + " space-y-3"}>
              <h2 className="text-lg font-semibold text-ink">Start your first practice {active === "reading" ? "passage" : "section"}</h2>
              <p className="text-muted">Submit a {moduleLabels[active]} attempt to see your scores and question-type accuracy here.</p>
              <Link href={catalogUrl(active)} className={primaryAction}>Find a practice test</Link>
            </div>
          )}
          <PracticeRecommendations module={active} />
        </>
      )}
    </section>
  );
}
