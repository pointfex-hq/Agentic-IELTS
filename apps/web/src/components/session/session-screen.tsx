"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { AudioPlayer } from "@/components/player";
import { QuestionRenderer } from "@/components/questions/registry";
import { apiClient } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { answersByQuestion, canNavigateToSection, formatDuration, hasAnswer, secondsUntil, type Answer, unansweredQuestionIds } from "@/lib/session/session-logic";

type AttemptState = components["schemas"]["AttemptState"];

function errorMessage(error: unknown, fallback: string) {
  const detail = error as { error?: { code?: string; message?: string } } | undefined;
  if (detail?.error?.code === "audio_already_played") return "You have already played this section’s audio. In exam mode it can play only once.";
  if (detail?.error?.code === "section_not_started") return "Start this section before requesting its audio.";
  if (detail?.error?.code === "attempt_already_submitted") return "This attempt was already submitted.";
  return detail?.error?.message ?? fallback;
}

export function SessionScreen({ attempt }: { attempt: AttemptState }) {
  const router = useRouter();
  const [sectionNo, setSectionNo] = useState(attempt.current_section ?? attempt.sections[0]?.section_no ?? 1);
  const [sections, setSections] = useState(attempt.sections);
  const [answers, setAnswers] = useState<Record<string, Answer>>(() => answersByQuestion(attempt.answers));
  const [saveStatus, setSaveStatus] = useState<"saved" | "saving" | "offline">("saved");
  const [error, setError] = useState<string>();
  const [reviewing, setReviewing] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [now, setNow] = useState(0);
  const [flagged, setFlagged] = useState<Set<string>>(() => new Set());
  const pendingRef = useRef<Record<string, Answer>>({});
  const current = sections.find((section) => section.section_no === sectionNo) ?? sections[0];
  const unanswered = useMemo(() => unansweredQuestionIds(sections, answers), [sections, answers]);

  useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), 1000); return () => window.clearInterval(timer); }, []);
  const flush = async () => {
    const batch = Object.entries(pendingRef.current).map(([question_id, response]) => ({ question_id, response }));
    if (!batch.length) return true;
    setSaveStatus("saving");
    const { data, error: apiError } = await apiClient.PUT("/api/v1/attempts/{id}/answers", { params: { path: { id: attempt.id } }, body: { answers: batch } });
    if (!data) { setSaveStatus("offline"); setError(errorMessage(apiError, "Answers are stored locally and will retry when you continue.")); return false; }
    for (const { question_id, response } of batch) if (pendingRef.current[question_id] === response) delete pendingRef.current[question_id];
    setSaveStatus("saved");
    return true;
  };
  const flushRef = useRef(flush);
  useEffect(() => { flushRef.current = flush; });
  useEffect(() => {
    const timer = window.setTimeout(() => void flushRef.current(), 500);
    return () => window.clearTimeout(timer);
  }, [answers]);
  useEffect(() => {
    const onPageHide = () => { void flushRef.current(); };
    window.addEventListener("pagehide", onPageHide);
    return () => window.removeEventListener("pagehide", onPageHide);
  }, []);
  useEffect(() => {
    if (saveStatus !== "offline") return;
    const retry = window.setTimeout(() => void flushRef.current(), 2000);
    return () => window.clearTimeout(retry);
  }, [saveStatus]);

  if (!current) return <p role="alert">This attempt has no sections.</p>;
  const deadline = now ? formatDuration(secondsUntil(current.deadline_at, now)) : "Calculating…";
  const setAnswer = (questionId: string, answer: Answer) => { pendingRef.current[questionId] = answer; setAnswers((value) => ({ ...value, [questionId]: answer })); };
  const fetchAudio = async () => {
    const started = await apiClient.POST("/api/v1/attempts/{id}/sections/{n}/start", { params: { path: { id: attempt.id, n: current.section_no } } });
    if (!started.data) throw new Error((started.error as { error?: { code?: string } } | undefined)?.error?.code ?? "section_not_started");
    setSections((items) => items.map((item) => item.section_no === started.data?.section_no ? started.data : item));
    const response = await apiClient.GET("/api/v1/attempts/{id}/sections/{n}/audio", { params: { path: { id: attempt.id, n: current.section_no } } });
    if (!response.data) throw new Error((response.error as { error?: { code?: string } } | undefined)?.error?.code ?? "audio_error");
    return response.data;
  };
  const submit = async () => {
    setSubmitting(true);
    if (!await flush()) { setSubmitting(false); return; }
    const { data, error: apiError } = await apiClient.POST("/api/v1/attempts/{id}/submit", { params: { path: { id: attempt.id } } });
    if (!data) { setError(errorMessage(apiError, "We could not submit this attempt.")); setSubmitting(false); return; }
    router.push(`/attempts/${encodeURIComponent(attempt.id)}/result`);
  };

  return <main className="space-y-6" aria-labelledby="session-heading">
    <header className="flex flex-wrap items-center justify-between gap-3"><div><p className="text-sm text-muted">{attempt.mode === "exam" ? "Exam mode" : "Practice mode"}</p><h1 id="session-heading" className="text-display text-ink">Section {current.section_no}</h1></div><p aria-live="polite" className="rounded-lg bg-brand-soft px-3 py-2 font-semibold tabular-nums">Time: {deadline}</p></header>
    <p aria-live="polite" className="text-sm text-muted">Answers: {saveStatus}</p>
    {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800">{error}</p>}
    <AudioPlayer key={current.section_no} mode={attempt.mode} fetchUrl={fetchAudio} onStarted={() => undefined} onEnded={() => undefined} onError={setError} />
    <nav aria-label="Sections" className="flex flex-wrap gap-2">{sections.map((section) => <button key={section.section_no} type="button" disabled={!canNavigateToSection(attempt.mode, attempt.current_section, section.section_no)} onClick={() => setSectionNo(section.section_no)} className="rounded border border-line px-3 py-2 disabled:opacity-50">Section {section.section_no}</button>)}</nav>
    <section aria-label="Question palette" className="flex flex-wrap gap-2">{current.groups.flatMap((group) => group.questions).map((question) => <button key={question.id} type="button" onClick={() => setFlagged((old) => { const next = new Set(old); if (next.has(question.id)) next.delete(question.id); else next.add(question.id); return next; })} className={(flagged.has(question.id) ? "bg-amber-100 text-amber-900" : hasAnswer(answers[question.id]) ? "bg-brand-soft text-brand-strong" : "bg-slate-100 text-muted") + " rounded px-2 py-1 text-sm"}>{question.number ?? "?"}</button>)}</section>
    <section className="space-y-5"><p className="text-muted">{current.instructions}</p>{current.groups.map((group) => <div key={group.id} className="rounded-xl border border-line/30 p-4">{group.questions.map((question) => { const answer = answers[question.id]; return <QuestionRenderer key={question.id} group={group} question={question} value={answer && "text" in answer ? { text: answer.text } : undefined} onChange={(value: components["schemas"]["TextAnswer"]) => setAnswer(question.id, value)} disabled={attempt.status === "submitted"} />; })}</div>)}</section>
    {!reviewing ? <button type="button" onClick={() => setReviewing(true)} className="rounded bg-brand px-5 py-3 font-semibold text-white">Review and submit</button> : <section role="dialog" aria-modal="true" aria-labelledby="review-heading" className="rounded-xl border border-line bg-surface p-5"><h2 id="review-heading" className="text-lg font-bold">Ready to submit?</h2><p className="mt-2 text-muted">{unanswered.length ? `${unanswered.length} question(s) are unanswered.` : "All questions have an answer."}</p><div className="mt-4 flex gap-2"><button type="button" onClick={() => void submit()} disabled={submitting} className="rounded bg-brand px-4 py-2 font-semibold text-white disabled:opacity-60">{submitting ? "Submitting…" : "Confirm submit"}</button><button type="button" onClick={() => setReviewing(false)} className="rounded border border-line px-4 py-2">Back to answers</button></div></section>}
  </main>;
}
