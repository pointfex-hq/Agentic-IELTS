"use client";

import { useEffect, useState } from "react";
import type { Answer } from "@/components/questions/types";
import { apiClient } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { Autosave, type SaveStatus } from "@/lib/session/autosave";
import { saveAnswers } from "@/lib/session/session-api";
import { answersByQuestion } from "@/lib/session/session-logic";
import { PassagePane } from "./passage-pane";
import { QuestionPane } from "./question-pane";

type AttemptState = components["schemas"]["AttemptState"];

export function ReadingSession({ attempt }: { attempt: AttemptState }) {
  const [sectionNo, setSectionNo] = useState(() => attempt.sections.find((section) => section.section_no === attempt.current_section)?.section_no ?? attempt.sections[0]?.section_no);
  const [answers, setAnswers] = useState<Record<string, Answer>>(() => answersByQuestion(attempt.answers));
  const [status, setStatus] = useState<SaveStatus>("saved");
  const [error, setError] = useState("");
  const [clock, setClock] = useState(() => ({ serverNow: attempt.server_now, now: Date.parse(attempt.server_now) }));
  const [autosave] = useState(() => new Autosave({
    save: (batch, keepalive) => saveAnswers(apiClient, attempt.id, batch, keepalive),
    onStatus: setStatus,
    onRejected: () => setError("Some answers could not be saved."),
    onStopped: () => setError("Answers can no longer be saved."),
  }));
  useEffect(() => {
    if (!attempt.deadline_at || attempt.status === "submitted") return;
    const serverNow = attempt.server_now;
    const base = Date.parse(serverNow);
    const started = performance.now();
    const timer = window.setInterval(() => setClock({ serverNow, now: base + performance.now() - started }), 1000);
    return () => window.clearInterval(timer);
  }, [attempt.server_now, attempt.deadline_at, attempt.status]);
  useEffect(() => {
    const onPageHide = () => autosave.flushOnExit();
    const onHidden = () => { if (document.visibilityState === "hidden") autosave.flushOnExit(); };
    window.addEventListener("pagehide", onPageHide);
    document.addEventListener("visibilitychange", onHidden);
    return () => { window.removeEventListener("pagehide", onPageHide); document.removeEventListener("visibilitychange", onHidden); autosave.flushOnExit(); autosave.dispose(); };
  }, [autosave]);
  const current = attempt.sections.find((section) => section.section_no === sectionNo);
  const now = clock.serverNow === attempt.server_now ? clock.now : Date.parse(attempt.server_now);
  const locked = attempt.status === "submitted" || status === "stopped" || Boolean(attempt.deadline_at && now >= Date.parse(attempt.deadline_at));
  const changeAnswer = (id: string, answer: Answer) => {
    if (locked) return;
    setAnswers((old) => ({ ...old, [id]: answer }));
    autosave.set(id, answer);
  };
  if (!current) return <p role="alert">This attempt has no passages.</p>;
  return <section className="space-y-4">
    <h1 className="text-2xl font-bold">Reading session</h1>
    <p aria-live="polite">{locked ? "Answers are locked." : `Save status: ${status}`}</p>
    {error && <p role="alert">{error}</p>}
    <nav aria-label="Passages" className="flex flex-wrap gap-2">{attempt.sections.map((section) => <button key={section.section_no} type="button" aria-current={section.section_no === sectionNo ? "page" : undefined} onClick={() => setSectionNo(section.section_no)} className="rounded border border-line px-3 py-2 aria-[current=page]:bg-brand-soft focus-visible:outline-[3px] focus-visible:outline-offset-[3px] focus-visible:outline-focus">Passage {section.section_no}</button>)}</nav>
    <div className="grid gap-4 min-[900px]:grid-cols-2"><PassagePane key={`passage-${current.section_no}`} passage={current.passage} /><QuestionPane key={`questions-${current.section_no}`} section={current} answers={answers} onChange={changeAnswer} disabled={locked} /></div>
  </section>;
}
