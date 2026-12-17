"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { apiClient } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

type TestDetail = components["schemas"]["TestDetail"];

export function StartTest({ test }: { test: TestDetail }) {
  const router = useRouter();
  const [mode, setMode] = useState<"exam" | "practice">("practice");
  const [selected, setSelected] = useState<number[]>([test.sections[0]?.section_no ?? 1]);
  const [error, setError] = useState<string>();
  const [starting, setStarting] = useState(false);
  const sections = test.sections.map(({ section_no }) => section_no);
  const effectiveSections = mode === "exam" ? sections : selected;

  const toggleSection = (sectionNo: number) => setSelected((current) => current.includes(sectionNo)
    ? current.filter((value) => value !== sectionNo)
    : [...current, sectionNo].sort((left, right) => left - right));

  const start = async () => {
    if (!effectiveSections.length) return;
    setStarting(true);
    setError(undefined);
    const { data, error: apiError } = await apiClient.POST("/api/v1/attempts", { body: { test_id: test.id, mode, section_nos: effectiveSections } });
    setStarting(false);
    if (!data) {
      setError(apiError?.error?.message ?? "We could not start this attempt. Please try again.");
      return;
    }
    router.push(`/attempts/${encodeURIComponent(data.id)}`);
  };

  return <section className="mx-auto max-w-2xl space-y-6" aria-labelledby="start-test-heading">
    <header><p className="text-sm font-semibold text-brand">Listening test</p><h1 id="start-test-heading" className="text-display text-ink">{test.title}</h1></header>
    <fieldset className="space-y-3 rounded-2xl border border-line/30 bg-surface p-5"><legend className="px-1 font-semibold text-ink">Choose a mode</legend>
      <label className="flex gap-3 rounded-lg border border-line p-4"><input type="radio" checked={mode === "practice"} onChange={() => setMode("practice")} /><span><strong>Practice</strong><br /><span className="text-sm text-muted">Choose sections and replay audio at your own pace.</span></span></label>
      <label className="flex gap-3 rounded-lg border border-line p-4"><input type="radio" checked={mode === "exam"} onChange={() => setMode("exam")} /><span><strong>Exam</strong><br /><span className="text-sm text-muted">All four sections, fixed order, audio plays once with no pause, seek or replay.</span></span></label>
    </fieldset>
    {mode === "practice" && <fieldset className="space-y-2 rounded-2xl border border-line/30 bg-surface p-5"><legend className="px-1 font-semibold text-ink">Practice sections</legend>{sections.map((sectionNo) => <label key={sectionNo} className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={selected.includes(sectionNo)} onChange={() => toggleSection(sectionNo)} />Section {sectionNo}</label>)}</fieldset>}
    {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800">{error}</p>}
    <button type="button" disabled={starting || !effectiveSections.length} onClick={() => void start()} className="rounded-lg bg-brand px-5 py-3 font-semibold text-white disabled:opacity-60">{starting ? "Starting…" : "Start attempt"}</button>
  </section>;
}
