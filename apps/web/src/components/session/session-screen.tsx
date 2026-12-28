"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { AudioPlayer } from "@/components/player";
import { ReadingSession } from "@/components/reading/reading-session";
import { QuestionRenderer } from "@/components/questions/registry";
import { apiClient } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { Autosave, type SaveStatus } from "@/lib/session/autosave";
import { saveAnswers, sectionAudio, startSection, submitAttempt, type ErrorCode, type ItemError } from "@/lib/session/session-api";
import { answersByQuestion, canAnswerSection, canNavigateToSection, formatDuration, hasAnswer, secondsUntil, timerAnnouncement, type Answer, unansweredQuestionIds } from "@/lib/session/session-logic";

type AttemptState = components["schemas"]["AttemptState"];

const saveStatusText: Record<SaveStatus, string> = {
  saved: "All answers saved",
  saving: "Saving…",
  offline: "Offline. Your answers are kept on this page and saved when the connection returns.",
  stopped: "Answers can no longer be saved.",
};

function stoppedMessage(code: ErrorCode | undefined) {
  if (code === "not_authenticated") return "Your session has ended. Sign in again; answers changed since the last save were not stored.";
  return "We could not save your answers. Reload the page to continue.";
}

function questionList(ids: string[], numbers: Map<string, number | null>) {
  return ids.map((id) => numbers.get(id) ?? "?").join(", ");
}

function rejectedMessage(items: ItemError[], numbers: Map<string, number | null>) {
  const closed = items.filter(({ code }) => code === "answer_not_editable").map(({ question_id }) => question_id);
  const invalid = items.filter(({ code }) => code !== "answer_not_editable").map(({ question_id }) => question_id);
  return [
    closed.length ? `Question ${questionList(closed, numbers)}: this section is closed, so the change was not saved.` : "",
    invalid.length ? `Question ${questionList(invalid, numbers)}: the answer was not accepted.` : "",
  ].filter(Boolean).join(" ");
}

export function SessionScreen({ attempt }: { attempt: AttemptState }) {
  if (attempt.module === "reading") return <ReadingSession attempt={attempt} />;
  return <ListeningSession attempt={attempt} />;
}

function ListeningSession({ attempt }: { attempt: AttemptState }) {
  const router = useRouter();
  const resultPath = `/attempts/${encodeURIComponent(attempt.id)}/result`;
  const submitted = attempt.status === "submitted";
  const sectionNos = useMemo(() => attempt.sections.map(({ section_no }) => section_no), [attempt.sections]);
  const numbers = useMemo(() => new Map(attempt.sections.flatMap((section) => section.groups.flatMap((group) => group.questions.map(({ id, number }) => [id, number] as const)))), [attempt.sections]);
  const [sections, setSections] = useState(attempt.sections);
  const [currentSection, setCurrentSection] = useState(attempt.current_section);
  const [sectionNo, setSectionNo] = useState(attempt.current_section ?? attempt.sections[0]?.section_no ?? 1);
  const [answers, setAnswers] = useState<Record<string, Answer>>(() => answersByQuestion(attempt.answers));
  const [saveStatus, setSaveStatus] = useState<SaveStatus>("saved");
  const [error, setError] = useState<string>();
  const [audioPlaying, setAudioPlaying] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [now, setNow] = useState(0);
  const [flagged, setFlagged] = useState<Set<string>>(() => new Set());
  const [autosave] = useState(() => new Autosave({
    save: (batch, keepalive) => saveAnswers(apiClient, attempt.id, batch, keepalive),
    onStatus: setSaveStatus,
    onRejected: (items) => setError(rejectedMessage(items, numbers)),
    onStopped: (code) => {
      if (code === "attempt_already_submitted") router.replace(resultPath);
      else setError(stoppedMessage(code));
    },
  }));
  const reviewRef = useRef<HTMLDialogElement>(null);
  const reviewHeadingRef = useRef<HTMLHeadingElement>(null);
  const unanswered = useMemo(() => unansweredQuestionIds(sections, answers), [sections, answers]);

  useEffect(() => {
    if (submitted) router.replace(resultPath);
  }, [submitted, resultPath, router]);
  useEffect(() => {
    // After a forward navigation Next keeps this page alive but hidden. A modal that is still
    // open there blocks every click on the next page.
    const dialog = reviewRef.current;
    return () => dialog?.close();
  }, []);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  useEffect(() => {
    const onPageHide = () => autosave.flushOnExit();
    const onHidden = () => { if (document.visibilityState === "hidden") autosave.flushOnExit(); };
    window.addEventListener("pagehide", onPageHide);
    document.addEventListener("visibilitychange", onHidden);
    return () => {
      window.removeEventListener("pagehide", onPageHide);
      document.removeEventListener("visibilitychange", onHidden);
      // Leaving the page inside the app: send what is still waiting for the debounce.
      autosave.flushOnExit();
      autosave.dispose();
    };
  }, [autosave]);

  const current = sections.find((section) => section.section_no === sectionNo) ?? sections[0];
  if (submitted) return <p role="status">This attempt was submitted. Opening your result…</p>;
  if (!current) return <p role="alert">This attempt has no sections.</p>;

  const exam = attempt.mode === "exam";
  // While exam audio plays its player stays mounted, whichever section is on screen.
  const playerSectionNo = exam && audioPlaying && currentSection !== null ? currentSection : current.section_no;
  const audioAlreadyPlayed = exam && playerSectionNo < (currentSection ?? 0);
  const editable = canAnswerSection(attempt.mode, currentSection, current.section_no);
  const timed = exam ? sections.find((section) => section.section_no === currentSection) : undefined;
  const timerText = !exam ? "No time limit"
    : !timed?.deadline_at ? "Starts with the audio"
    : now ? `Section ${timed.section_no}: ${formatDuration(secondsUntil(timed.deadline_at, now))}` : "Calculating…";
  const milestone = timed?.deadline_at && now ? timerAnnouncement(secondsUntil(timed.deadline_at, now)) : "";
  const flaggedIds = [...flagged];

  const setAnswer = (questionId: string, answer: Answer) => {
    setAnswers((value) => ({ ...value, [questionId]: answer }));
    autosave.set(questionId, answer);
  };
  const toggleFlag = (questionId: string) => setFlagged((old) => {
    const next = new Set(old);
    if (next.has(questionId)) next.delete(questionId);
    else next.add(questionId);
    return next;
  });
  const fetchAudio = async () => {
    const started = await startSection(apiClient, attempt.id, playerSectionNo);
    setSections((items) => items.map((item) => item.section_no === started.section_no ? started : item));
    setCurrentSection((value) => Math.max(value ?? 0, started.section_no));
    return sectionAudio(apiClient, attempt.id, playerSectionNo);
  };
  const submit = async () => {
    setSubmitting(true);
    setError(undefined);
    const result = await submitAttempt(apiClient, attempt.id, () => autosave.flush());
    if (result.ok) {
      reviewRef.current?.close();
      router.push(resultPath);
      return;
    }
    setError(result.code ? `We could not submit this attempt (${result.code}).` : "Some answers are not saved yet. Check your connection and try again.");
    setSubmitting(false);
  };

  const openReview = () => {
    setReviewing(true);
    reviewRef.current?.showModal();
    // Not the first button: a second press of Enter would submit the attempt.
    reviewHeadingRef.current?.focus();
  };
  const errorMessage = error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800">{error}</p>;

  return <section className="space-y-6" aria-labelledby="session-heading">
    <header><p className="text-sm text-muted">{exam ? "Exam mode" : "Practice mode"}</p><h1 id="session-heading" className="text-display text-ink">Section {current.section_no}</h1></header>
    <p className={"w-fit rounded-lg bg-brand-soft px-3 py-2 font-semibold tabular-nums" + (exam ? " sticky top-2 z-10" : "")}>Time: {timerText}</p>
    <p aria-live="polite" className="sr-only">{milestone && `Section ${timed?.section_no}: ${milestone}`}</p>
    <p aria-live="polite" className="text-sm text-muted">{saveStatusText[saveStatus]}</p>
    {!reviewing && errorMessage}
    {audioAlreadyPlayed
      ? <p className="rounded-lg border border-line p-3 text-muted">The audio for this section has already played. You can still check your answers.</p>
      : <AudioPlayer key={playerSectionNo} mode={attempt.mode} fetchUrl={fetchAudio} onStarted={() => setAudioPlaying(true)} onEnded={() => setAudioPlaying(false)} onError={setError} />}
    <nav aria-label="Sections" className="flex flex-wrap gap-2">{sections.map((section) => <button key={section.section_no} type="button" aria-current={section.section_no === current.section_no ? "step" : undefined} disabled={!canNavigateToSection(attempt.mode, currentSection, section.section_no, sectionNos, audioPlaying)} onClick={() => setSectionNo(section.section_no)} className="rounded border border-line px-3 py-2 aria-[current=step]:bg-brand-soft disabled:opacity-50">Section {section.section_no}</button>)}</nav>
    <section aria-label="Question palette" className="space-y-2">
      <p className="text-sm text-muted">Select a number to flag a question for review.</p>
      <div className="flex flex-wrap gap-2">{current.groups.flatMap((group) => group.questions).map((question) => {
        const answered = hasAnswer(answers[question.id]);
        const isFlagged = flagged.has(question.id);
        return <button key={question.id} type="button" aria-pressed={isFlagged} aria-label={`Question ${question.number ?? "?"}, ${answered ? "answered" : "unanswered"}${isFlagged ? ", flagged" : ""}`} onClick={() => toggleFlag(question.id)} className={(answered ? "bg-brand-soft text-brand-strong" : "bg-slate-100 text-muted") + (isFlagged ? " ring-2 ring-amber-500" : "") + " min-w-11 rounded px-2 py-1 text-sm"}>{question.number ?? "?"}{isFlagged ? " ⚑" : ""}</button>;
      })}</div>
    </section>
    <section className="space-y-5">
      <p className="text-muted">{current.instructions}</p>
      {!editable && <p className="text-sm text-muted">You can answer these questions once this section&apos;s audio starts.</p>}
      {current.groups.map((group) => <div key={group.id} className="rounded-xl border border-line/30 p-4"><QuestionRenderer group={group} answers={answers} onChange={setAnswer} disabled={!editable} /></div>)}
    </section>
    <button type="button" onClick={openReview} className="rounded bg-brand px-5 py-3 font-semibold text-white">Review and submit</button>
    <dialog ref={reviewRef} aria-labelledby="review-heading" onClose={() => { if (!reviewRef.current?.open) setReviewing(false); }} className="m-auto w-[calc(100%-2rem)] max-w-lg rounded-xl border border-line bg-surface p-5 text-ink backdrop:bg-ink/60">
      <h2 ref={reviewHeadingRef} id="review-heading" tabIndex={-1} className="text-lg font-bold outline-none">Ready to submit?</h2>
      <p className="mt-2 text-muted">{unanswered.length ? `${unanswered.length} question(s) are unanswered: ${questionList(unanswered, numbers)}.` : "All questions have an answer."}</p>
      {flaggedIds.length > 0 && <p className="mt-1 text-muted">Flagged for review: {questionList(flaggedIds, numbers)}.</p>}
      {reviewing && errorMessage && <div className="mt-3">{errorMessage}</div>}
      <div className="mt-4 flex flex-wrap gap-2"><button type="button" onClick={() => void submit()} disabled={submitting} className="rounded bg-brand px-4 py-2 font-semibold text-white disabled:opacity-60">{submitting ? "Submitting…" : "Confirm submit"}</button><button type="button" onClick={() => reviewRef.current?.close()} className="rounded border border-line px-4 py-2">Back to answers</button></div>
    </dialog>
  </section>;
}
