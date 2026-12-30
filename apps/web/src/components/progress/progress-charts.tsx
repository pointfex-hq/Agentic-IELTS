import { useEffect, useRef, type ReactNode } from "react";

import { ScrollRegion } from "@/components/scroll-region";
import { questionTypeLabels } from "@/components/results/results-screen";
import type { components } from "@/lib/api/schema";

import type { ProgressModule } from "./progress-query";

type Attempt = components["schemas"]["AttemptSummary"];
type ErrorTag = components["schemas"]["ErrorTag"];
type TypeAccuracy = components["schemas"]["TypeAccuracy"];

const labels = {
  spelling: "Spelling",
  plural: "Singular and plural",
  word_limit: "Word limit",
  number_confusion: "Number confusion",
  blank: "Unanswered",
  distractor_trap: "Distractors",
  paraphrase_miss: "Missed paraphrases",
  missed_signpost: "Missed signposts",
  tfng_confusion: "True, false or not given mix-ups",
  main_idea_miss: "Missed main ideas",
  other: "Other",
} satisfies Record<ErrorTag, string>;

const percentFormat = new Intl.NumberFormat("en", {
  style: "percent",
  maximumFractionDigits: 1,
});
const shortDate = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeZone: "UTC" });
const tableDate = new Intl.DateTimeFormat("en", {
  dateStyle: "medium",
  timeStyle: "short",
  timeZone: "UTC",
});

const tableCell = "px-3 py-2";
const chartCard = "min-w-0 space-y-4 rounded-2xl border border-line/30 bg-surface p-5 sm:p-6";
const heading = "text-lg font-semibold text-ink";
const maxScore = 40;
const scoreScaleId = "progress-raw-score-scale";

function ChartTable({ name, columns, children, descriptionId }: {
  name: string;
  columns: readonly string[];
  children: ReactNode;
  descriptionId?: string;
}) {
  return (
    <details className="border-t border-line/20 pt-3">
      <summary className="w-fit cursor-pointer rounded-sm py-3 text-sm font-semibold text-brand-strong focus-visible:outline-3 focus-visible:outline-offset-3 focus-visible:outline-focus">
        View {name} data table
      </summary>
      <ScrollRegion label={`${name} data table`} className="mt-3">
        <table aria-describedby={descriptionId} className="w-full text-left text-sm tabular-nums text-ink">
          <caption className="sr-only">{name} chart data</caption>
          <thead className="bg-slate-100">
            <tr>{columns.map((column) => <th key={column} scope="col" className={tableCell}>{column}</th>)}</tr>
          </thead>
          <tbody className="divide-y divide-slate-200">{children}</tbody>
        </table>
      </ScrollRegion>
    </details>
  );
}

function Bar({ label, value, fraction }: { label: string; value: string; fraction: number }) {
  return (
    <li className="space-y-1.5">
      <div className="flex items-baseline justify-between gap-4 text-sm">
        <span className="text-ink">{label}</span>
        <span className="shrink-0 font-semibold tabular-nums text-ink">{value}</span>
      </div>
      <div className="h-2 rounded-full bg-slate-100">
        <div className="h-full rounded-full bg-brand" style={{ width: String(fraction * 100) + "%" }} />
      </div>
    </li>
  );
}

export function AccuracyChart({ rows, recent }: { rows: TypeAccuracy[]; recent: boolean }) {
  const accuracyRows = rows.map(({ question_type, correct, attempted }) => ({
    label: questionTypeLabels[question_type],
    correct,
    attempted,
    fraction: attempted > 0 ? correct / attempted : 0,
  }));
  return (
    <section className={chartCard} aria-labelledby="progress-accuracy">
      <header>
        <h2 id="progress-accuracy" className={heading}>Accuracy by question type</h2>
        <p className="mt-1 text-sm text-muted">{recent ? "Last five attempts" : "All attempts"}</p>
      </header>
      {accuracyRows.length === 0 ? <p className="text-sm text-muted">Accuracy data is still processing.</p> : (
        <>
          <div role="img" aria-label="Bar chart of accuracy from 0 to 100 percent. Exact values are in the accuracy data table.">
            <ul className="space-y-4">
              {accuracyRows.map(({ label, fraction }) => (
                <Bar key={label} label={label} value={percentFormat.format(fraction)} fraction={fraction} />
              ))}
            </ul>
          </div>
          <ChartTable name="accuracy" columns={["Question type", "Correct", "Attempted", "Accuracy"]}>
            {accuracyRows.map(({ label, correct, attempted, fraction }) => (
              <tr key={label}>
                <th scope="row" className={tableCell}>{label}</th>
                <td className={tableCell}>{correct}</td>
                <td className={tableCell}>{attempted}</td>
                <td className={tableCell}>{percentFormat.format(fraction)}</td>
              </tr>
            ))}
          </ChartTable>
        </>
      )}
    </section>
  );
}

export function ErrorTagsChart({ tags }: { tags: components["schemas"]["ProgressSummary"]["error_tags"] }) {
  const rows = Object.entries(tags);
  const largest = Math.max(1, ...rows.map(([, count]) => count));
  const labelFor = (tag: string) => Object.hasOwn(labels, tag) ? labels[tag as ErrorTag] : tag.replaceAll("_", " ");
  return (
    <section className={chartCard} aria-labelledby="progress-errors">
      <h2 id="progress-errors" className={heading}>Top error tags</h2>
      {rows.length === 0 ? <p className="text-sm text-muted">No error tags have been recorded yet.</p> : (
        <>
          <div role="img" aria-label="Horizontal bar chart of recorded errors by tag. Exact counts are in the error tags data table.">
            <ul className="space-y-4">
              {rows.map(([tag, count]) => (
                <Bar key={tag} label={labelFor(tag)} value={String(count)} fraction={count / largest} />
              ))}
            </ul>
          </div>
          <ChartTable name="error tags" columns={["Error tag", "Count"]}>
            {rows.map(([tag, count]) => (
              <tr key={tag}>
                <th scope="row" className={tableCell}>{labelFor(tag)}</th>
                <td className={tableCell}>{count}</td>
              </tr>
            ))}
          </ChartTable>
        </>
      )}
    </section>
  );
}

function ScoreLine({ attempts }: { attempts: Attempt[] }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = canvasRef.current;
    const context = canvas?.getContext("2d");
    if (!canvas || !context) return;

    const { width, height } = canvas;
    const inset = 8;
    const points = attempts.map(({ raw_score }, index) => ({
      x: attempts.length === 1 ? width / 2 : inset + index * (width - 2 * inset) / (attempts.length - 1),
      y: height - inset - raw_score * (height - 2 * inset) / maxScore,
    }));
    context.clearRect(0, 0, width, height);
    context.strokeStyle = getComputedStyle(canvas).color;
    context.fillStyle = context.strokeStyle;
    context.lineWidth = 4;
    context.lineJoin = "round";
    context.beginPath();
    for (const [index, point] of points.entries()) {
      if (index === 0) context.moveTo(point.x, point.y);
      else context.lineTo(point.x, point.y);
    }
    context.stroke();
    for (const { x, y } of points) {
      context.beginPath();
      context.arc(x, y, 5, 0, 2 * Math.PI);
      context.fill();
    }
  }, [attempts]);

  return (
    <div className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-2">
      <div aria-hidden="true" className="flex flex-col justify-between py-0.5 text-xs tabular-nums text-muted">
        {[40, 30, 20, 10, 0].map((score) => <span key={score}>{score}</span>)}
      </div>
      <div className="relative h-40 sm:h-48">
        <div aria-hidden="true" className="absolute inset-0 flex flex-col justify-between py-2">
          {[40, 30, 20, 10, 0].map((score) => <div key={score} className="border-t border-slate-200" />)}
        </div>
        <canvas
          ref={canvasRef}
          width={800}
          height={240}
          className="relative block h-full w-full text-brand"
          role="img"
          aria-label="Line chart of raw scores in submission order, oldest to newest. Exact scores and available band estimates are in the attempt history data table."
          aria-describedby={scoreScaleId}
        />
      </div>
      <div aria-hidden="true" className="col-start-2 flex flex-wrap justify-between gap-1 text-xs text-muted">
        <span>{shortDate.format(new Date(attempts[0].submitted_at))}</span>
        {attempts.length > 1 && <span>{shortDate.format(new Date(attempts[attempts.length - 1].submitted_at))}</span>}
      </div>
    </div>
  );
}

export function HistoryChart({ history, module }: { history: Attempt[]; module: ProgressModule }) {
  const attempts = history.toSorted((left, right) => Date.parse(left.submitted_at) - Date.parse(right.submitted_at));
  const showBands = attempts.some(({ band_estimate }) => band_estimate !== null);
  const latestBand = attempts[attempts.length - 1]?.band_estimate;
  return (
    <section className={chartCard} aria-labelledby="progress-history">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="progress-history" className={heading}>Attempts over time</h2>
        {latestBand != null && <p className="text-sm text-muted">
          Latest estimated band <strong className="text-ink">{latestBand.toFixed(1)}</strong>
        </p>}
      </header>
      {attempts.length === 0 ? <p className="text-sm text-muted">No submitted attempts yet.</p> : (
        <>
          <div className="space-y-1 text-sm text-muted">
            <p className="font-medium">Raw score</p>
            <p id={scoreScaleId}>
              Full tests are out of 40. {module === "reading"
                ? "Practice scores depend on the passages selected."
                : "Practice attempts are out of 10 per section."}{" "}
              A lower raw score can reflect fewer questions.
            </p>
          </div>
          <ScoreLine attempts={attempts} />
          <ChartTable name="attempt history" descriptionId={scoreScaleId} columns={showBands
            ? ["Submitted (UTC)", "Mode", "Raw score", "Band estimate"]
            : ["Submitted (UTC)", "Mode", "Raw score"]}>
            {attempts.map((attempt) => (
              <tr key={attempt.id}>
                <th scope="row" className={tableCell}>
                  <time dateTime={attempt.submitted_at}>{tableDate.format(new Date(attempt.submitted_at))}</time>
                </th>
                <td className={tableCell}>{attempt.mode === "exam" ? "Exam" : "Practice"}</td>
                <td className={tableCell}>{attempt.raw_score}</td>
                {showBands && <td className={tableCell}>{attempt.band_estimate?.toFixed(1) ?? <span aria-label="No estimate">—</span>}</td>}
              </tr>
            ))}
          </ChartTable>
        </>
      )}
    </section>
  );
}
