"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { questionTypeLabels } from "@/components/results/results-screen";
import { apiClient } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

import { examTypeLabels } from "./test-catalog";

type TestDetail = components["schemas"]["TestDetail"];
type Mode = components["schemas"]["StartAttempt"]["mode"];

const card = "space-y-4 rounded-2xl border border-line/30 bg-surface p-5";
const startButton = "rounded-lg bg-brand px-5 py-3 font-semibold text-white hover:bg-brand-strong disabled:opacity-60";

export function StartReadingTest({ test }: { test: TestDetail }) {
  const router = useRouter();
  const passages = test.sections.map(({ section_no }) => section_no);
  const [selected, setSelected] = useState<number[]>(passages.slice(0, 1));
  const [error, setError] = useState<{ mode: Mode; message: string }>();
  const [starting, setStarting] = useState<Mode>();

  const start = async (mode: Mode, section_nos: number[]) => {
    setStarting(mode);
    setError(undefined);
    let message = "We could not start this attempt. Please try again.";
    try {
      const { data, error: apiError } = await apiClient.POST("/api/v1/attempts", { body: { test_id: test.id, mode, section_nos } });
      if (data) return router.push(`/attempts/${encodeURIComponent(data.id)}`);
      message = apiError?.error?.message ?? message;
    } catch {
      // Offline: keep the general message.
    } finally {
      setStarting(undefined);
    }
    setError({ mode, message });
  };

  const failure = (mode: Mode) => error?.mode === mode && <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800">{error.message}</p>;

  return <section className="mx-auto max-w-2xl space-y-6" aria-labelledby="start-test-heading">
    <header><p className="text-sm font-semibold text-brand">Reading test{test.exam_type && ` · ${examTypeLabels[test.exam_type]}`}</p><h1 id="start-test-heading" className="text-display text-ink">{test.title}</h1></header>

    <section aria-labelledby="passages-heading" className={card}>
      <h2 id="passages-heading" className="text-lg font-bold text-ink">Passages</h2>
      <ol className="space-y-4">{test.sections.map(({ section_no, title, n_questions, question_types }) => <li key={section_no}>
        <h3 className="font-semibold text-ink">Passage {section_no}{title && `: ${title}`}</h3>
        <p className="text-sm text-muted">{n_questions} {n_questions === 1 ? "question" : "questions"}</p>
        {Boolean(question_types?.length) && <p className="text-sm text-muted">Question types: {question_types?.map((type) => questionTypeLabels[type]).join(", ")}</p>}
      </li>)}</ol>
    </section>

    <section aria-labelledby="exam-heading" className={card}>
      <h2 id="exam-heading" className="text-lg font-bold text-ink">Exam</h2>
      <p className="text-muted">One 60-minute timer for all passages, no pauses.</p>
      {failure("exam")}
      <button type="button" disabled={Boolean(starting)} onClick={() => void start("exam", passages)} className={startButton}>{starting === "exam" ? "Starting…" : "Full test (60 minutes)"}</button>
    </section>

    <section aria-labelledby="practice-heading" className={card}>
      <h2 id="practice-heading" className="text-lg font-bold text-ink">Practice</h2>
      <fieldset><legend className="text-muted">Choose 1 to 3 passages. There is no time limit.</legend>
        {passages.map((passage) => <label key={passage} className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={selected.includes(passage)} onChange={({ target }) => setSelected(passages.filter((other) => other === passage ? target.checked : selected.includes(other)))} />Passage {passage}</label>)}
      </fieldset>
      {failure("practice")}
      <button type="button" disabled={Boolean(starting) || !selected.length} onClick={() => void start("practice", selected)} className={startButton}>{starting === "practice" ? "Starting…" : "Practice a passage"}</button>
    </section>

    <p className="text-sm text-muted">If you already have an unfinished attempt in the same mode, it opens again with its own passages.</p>
  </section>;
}
