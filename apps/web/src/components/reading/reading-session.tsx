"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import { flushSync } from "react-dom";
import type { Answer, Question } from "@/components/questions/types";
import { apiClient } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { Autosave, type SaveStatus as Status } from "@/lib/session/autosave";
import { saveAnswers, submitAttempt, type ErrorCode, type ItemError } from "@/lib/session/session-api";
import { answersByQuestion, unansweredQuestionIds } from "@/lib/session/session-logic";
import { goToQuestion, Navigator } from "./navigator";
import { PassagePane } from "./passage-pane";
import { QuestionPane } from "./question-pane";
import { SaveStatus } from "./save-status";
import { SubmitDialog } from "./submit-dialog";
import { Timer, useSecondsLeft } from "./timer";

type AttemptState = components["schemas"]["AttemptState"];

function stoppedMessage(code: ErrorCode | undefined) {
  if (code === "not_authenticated") return "Your session has ended. Sign in again; answers changed since the last save were not stored.";
  return "We could not save your answers. Reload the page to continue.";
}

function questionNumbers(sections: AttemptState["sections"], ids: Iterable<string>) {
  const wanted = new Set(ids);
  return sections.flatMap((section) => section.groups.flatMap((group) => group.questions))
    .filter(({ id }) => wanted.has(id)).map(({ number }) => String(number ?? "?"));
}

function rejectedMessage(sections: AttemptState["sections"], items: ItemError[]) {
  const numbers = (late: boolean) => questionNumbers(sections, items.filter(({ code }) => (code === "answer_not_editable") === late).map(({ question_id }) => question_id)).join(", ");
  const [late, invalid] = [numbers(true), numbers(false)];
  return [
    late && `Question ${late}: answers are closed, so the change was not saved.`,
    invalid && `Question ${invalid}: the answer was not accepted.`,
  ].filter(Boolean).join(" ");
}

export function ReadingSession({ attempt }: { attempt: AttemptState }) {
  const router = useRouter();
  const resultPath = `/attempts/${encodeURIComponent(attempt.id)}/result`;
  const [sectionNo, setSectionNo] = useState(() => attempt.sections.find((section) => section.section_no === attempt.current_section)?.section_no ?? attempt.sections[0]?.section_no);
  const [answers, setAnswers] = useState<Record<string, Answer>>(() => answersByQuestion(attempt.answers));
  const [flagged, setFlagged] = useState<ReadonlySet<string>>(() => new Set());
  const [status, setStatus] = useState<Status>("saved");
  const [error, setError] = useState("");
  const [reviewing, setReviewing] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submittedHere, setSubmittedHere] = useState(false);
  /** The server refused a change because the deadline and its grace period are over. */
  const [closed, setClosed] = useState(false);
  /** The automatic submit. "waiting": the endpoint was not called, because answers could not be saved yet. */
  const autoSubmit = useRef<"ready" | "waiting" | "done">("ready");
  const panesRef = useRef<HTMLDivElement>(null);

  const [{ autosave, refusal }] = useState(() => {
    /** What the server refused so far. A submit that is under way reads it after its own save. */
    const refusal: { closed?: boolean; stopped?: { code: ErrorCode | undefined } } = {};
    const close = () => {
      refusal.closed = true;
      setClosed(true);
    };
    const autosave = new Autosave({
      save: (batch, keepalive) => saveAnswers(apiClient, attempt.id, batch, keepalive),
      onStatus: setStatus,
      onRejected: (items) => {
        if (items.some(({ code }) => code === "answer_not_editable")) close();
        setError(rejectedMessage(attempt.sections, items));
      },
      onStopped: (code) => {
        refusal.stopped = { code };
        if (code === "attempt_already_submitted") setSubmittedHere(true);
        else if (code === "answer_not_editable") close();
        else setError(stoppedMessage(code));
      },
    });
    return { autosave, refusal };
  });
  useEffect(() => {
    const onPageHide = () => autosave.flushOnExit();
    const onHidden = () => { if (document.visibilityState === "hidden") autosave.flushOnExit(); };
    window.addEventListener("pagehide", onPageHide);
    document.addEventListener("visibilitychange", onHidden);
    return () => { window.removeEventListener("pagehide", onPageHide); document.removeEventListener("visibilitychange", onHidden); autosave.flushOnExit(); autosave.dispose(); };
  }, [autosave]);

  const submitted = attempt.status === "submitted" || submittedHere;
  const seconds = useSecondsLeft({ deadlineAt: attempt.deadline_at ?? null, serverNow: attempt.server_now, running: !submitted });
  const timeUp = seconds === 0 && !submitted;
  // Also while submitting: an answer typed then could miss the submit.
  const locked = submitted || submitting || closed || timeUp || status === "stopped";
  /** Nothing can be changed any more, so there is nothing to review before submitting. */
  const onlySubmit = !submitted && (closed || timeUp);

  /** Returns true once the attempt is submitted. */
  const submit = async () => {
    setSubmitting(true);
    setError("");
    let saved = false;
    // Answers the server no longer accepts must not hold the submit back.
    const result = await submitAttempt(apiClient, attempt.id, async () => saved = await autosave.flush() || Boolean(refusal.closed));
    setSubmitting(false);
    if (result.ok) {
      setSubmittedHere(true);
      return true;
    }
    if (!saved && autoSubmit.current === "done") autoSubmit.current = "waiting";
    const { stopped } = refusal;
    if (stopped?.code === "attempt_already_submitted") return true;
    if (!saved && stopped) setError(stoppedMessage(stopped.code));
    else if (result.code === "not_authenticated") setError(stoppedMessage(result.code));
    else if (result.code) setError(`We could not submit this attempt (${result.code}).`);
    else setError(saved ? "We could not submit this attempt. Check your connection and try again." : "Some answers are not saved yet. Check your connection and try again.");
    return false;
  };
  const submitAndShowResult = async () => {
    if (await submit()) router.push(resultPath);
  };
  const submitAtZero = useEffectEvent(() => {
    if (autoSubmit.current === "done" || (autoSubmit.current === "waiting" && status !== "saved")) return;
    autoSubmit.current = "done";
    void submit();
  });
  useEffect(() => {
    // A submit by hand that is still running gets to finish first. `status` brings a waiting submit back.
    if (timeUp && !submitting) submitAtZero();
  }, [timeUp, submitting, status]);

  const current = attempt.sections.find((section) => section.section_no === sectionNo);
  const changeAnswer = (id: string, answer: Answer) => {
    if (locked) return;
    setAnswers((old) => ({ ...old, [id]: answer }));
    autosave.set(id, answer);
  };
  const toggleFlag = (id: string) => setFlagged((old) => {
    const next = new Set(old);
    if (!next.delete(id)) next.add(id);
    return next;
  });
  const selectQuestion = (targetSection: number, question: Question) => {
    // The passage has to be on screen before its question can be scrolled to.
    flushSync(() => setSectionNo(targetSection));
    if (panesRef.current) goToQuestion(panesRef.current, question);
  };
  if (!current) return <p role="alert">This attempt has no passages.</p>;
  const errorMessage = error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800">{error}</p>;
  const showTimer = seconds !== null && !submitted;
  const passageButtonSize = showTimer ? "flex-1 px-1 text-sm sm:flex-none sm:px-3 sm:text-base" : "px-3";
  return <section className="grid grid-cols-[minmax(0,1fr)_auto] gap-y-4">
    <h1 className="text-2xl font-bold">Reading session</h1>
    {/* Keep the clock beside the navigator and the reading panes, even when the warning wraps. */}
    {showTimer && (
      <div className="sticky top-2 z-10 col-start-2 row-span-2 row-start-1 ml-2 w-17 self-start sm:ml-4 sm:w-40">
        <Timer seconds={seconds} />
      </div>
    )}
    <div className="col-start-1 min-w-0 space-y-4">
      {!submitted && !closed && <SaveStatus status={status} />}
      <div role="status">
        {submitted && <p className="rounded-lg border border-line p-3">This attempt was submitted. Your answers are locked. <Link href={resultPath} className="font-semibold text-brand-strong underline">See your result</Link></p>}
        {onlySubmit && <p className="rounded-lg border border-line p-3">{timeUp ? "Time is up. Your answers are locked." : "Your answers can no longer be changed. Submit the attempt to see your result."}</p>}
      </div>
      {(submitted || !reviewing) && errorMessage}
      {onlySubmit && <button type="button" onClick={() => void submitAndShowResult()} disabled={submitting} className="rounded bg-brand px-5 py-3 font-semibold text-white disabled:opacity-60">{submitting ? "Submitting…" : "Submit attempt"}</button>}
      <nav aria-label="Passages" className="flex flex-wrap gap-2">{attempt.sections.map((section) => <button key={section.section_no} type="button" aria-current={section.section_no === sectionNo ? "page" : undefined} onClick={() => setSectionNo(section.section_no)} className={"rounded border border-line py-2 aria-[current=page]:bg-brand-soft focus-visible:outline-[3px] focus-visible:outline-offset-[3px] focus-visible:outline-focus " + passageButtonSize}>Passage {section.section_no}</button>)}</nav>
      <Navigator sections={attempt.sections} answers={answers} flagged={flagged} onSelect={selectQuestion} />
      <div ref={panesRef} className={"grid gap-4 min-[900px]:grid-cols-2" + (showTimer ? " max-sm:[&>section]:px-2" : "")}><PassagePane key={`passage-${current.section_no}`} passage={current.passage} /><QuestionPane key={`questions-${current.section_no}`} section={current} answers={answers} onChange={changeAnswer} disabled={locked} flagged={flagged} onToggleFlag={toggleFlag} /></div>
      {!submitted && <SubmitDialog unanswered={questionNumbers(attempt.sections, unansweredQuestionIds(attempt.sections, answers))} flagged={questionNumbers(attempt.sections, flagged)} open={reviewing} onOpenChange={setReviewing} showTrigger={!onlySubmit} submitting={submitting} error={errorMessage} onSubmit={() => void submitAndShowResult()} />}
    </div>
  </section>;
}
