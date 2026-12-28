"use client";

import { useQuery } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { type Ref, useEffect, useRef, useState } from "react";

import { AudioPlayer } from "@/components/player";
import { apiClient } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

import { evidenceLineIndex, evidenceWindow, quoteRange } from "./evidence";
import { feedbackQueryOptions, type FeedbackLang } from "./feedback-query";
import { ReadingFeedback } from "./reading-feedback";

type QuestionResult = components["schemas"]["QuestionResult"];
type FeedbackItem = components["schemas"]["FeedbackItem"];
type SectionTranscript = components["schemas"]["SectionTranscript"];
type TranscriptLine = components["schemas"]["TranscriptLine"];

const languages = { en: "English", bn: "বাংলা" } satisfies Record<FeedbackLang, string>;

const answerText = (answer: QuestionResult["response"]) =>
  !answer ? "No answer" : ("text" in answer ? answer.text : answer.choice) || "No answer";

const promptText = (prompt: Record<string, unknown>) =>
  [prompt.label, prompt.stem, prompt.item].find((value): value is string => typeof value === "string") ?? "Question";

const correctText = (answer: QuestionResult["correct_answer"]) => (Array.isArray(answer) ? answer.join(", ") : answer);

export function FeedbackRoute() {
  const id = useParams<{ id: string }>()?.id;
  return id ? <FeedbackScreen attemptId={id} /> : <p role="status">Loading feedback…</p>;
}

export function FeedbackScreen({ attemptId }: { attemptId: string }) {
  const [lang, setLang] = useState<FeedbackLang>("en");
  const [selected, setSelected] = useState<string>();
  const transcriptRef = useRef<HTMLElement>(null);

  const attempt = useQuery({
    queryKey: ["attempt", attemptId],
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/v1/attempts/{id}", { params: { path: { id: attemptId } } });
      if (!data) throw new Error("Attempt unavailable");
      return data;
    },
  });
  const result = useQuery({
    queryKey: ["result", attemptId],
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/v1/attempts/{id}/result", { params: { path: { id: attemptId } } });
      if (!data) throw new Error("Result unavailable");
      return data;
    },
  });
  const feedback = useQuery(feedbackQueryOptions(attemptId, lang));

  const selectedResult = result.data?.questions.find((question) => question.question_id === selected);
  const sectionNo = attempt.data?.sections.find((section) =>
    section.groups.some((group) => group.questions.some((question) => question.id === selected)),
  )?.section_no;
  const transcript = useQuery({
    enabled: sectionNo !== undefined,
    queryKey: ["transcript", attemptId, sectionNo],
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/v1/attempts/{id}/sections/{n}/transcript", {
        params: { path: { id: attemptId, n: sectionNo ?? 0 } },
      });
      if (!data) throw new Error("Transcript unavailable");
      return data;
    },
  });

  const header = (
    <header className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 id="feedback-heading" className="text-display text-ink">Feedback</h1>
        <p className="text-muted">Review the evidence behind each answer.</p>
      </div>
      <div role="group" aria-label="Feedback language" className="flex gap-2">
        {(Object.keys(languages) as FeedbackLang[]).map((value) => (
          <button
            key={value}
            type="button"
            lang={value}
            aria-pressed={lang === value}
            onClick={() => setLang(value)}
            className="rounded border border-line px-3 py-2 aria-pressed:bg-brand-soft"
          >
            {languages[value]}
          </button>
        ))}
      </div>
    </header>
  );
  if (attempt.data && result.data?.module === "reading") {
    return (
      <article className="space-y-6" aria-labelledby="feedback-heading">
        {header}
        <ReadingFeedback attempt={attempt.data} result={result.data} feedback={feedback} />
      </article>
    );
  }

  if (attempt.isPending || result.isPending || feedback.isPending) return <FeedbackLoading />;
  if (attempt.isError || result.isError || feedback.isError) {
    return <p role="alert">We couldn’t load feedback. Please try again.</p>;
  }

  const questions = new Map(
    attempt.data.sections.flatMap((section) => section.groups.flatMap((group) => group.questions)).map((question) => [
      question.id,
      question,
    ]),
  );
  const explanations = new Map(feedback.data.items.map((item) => [item.question_id, item]));
  const switching = feedback.isPlaceholderData;

  return (
    <article className="space-y-6" aria-labelledby="feedback-heading">
      {header}
      {feedback.data.status === "pending" && (
        <div role="status" className="animate-pulse rounded-xl bg-slate-100 p-5">Preparing your explanations…</div>
      )}
      <div className="grid gap-6 lg:grid-cols-[1fr_1fr]">
        <section className="space-y-3" aria-label="Incorrect answers" aria-busy={switching}>
          {result.data.questions
            .filter((row) => !row.is_correct)
            .map((row) => (
              <FeedbackCard
                key={row.question_id}
                row={row}
                prompt={promptText(questions.get(row.question_id)?.prompt ?? {})}
                item={explanations.get(row.question_id)}
                switching={switching}
                selected={row.question_id === selected}
                lang={lang}
                onListen={() => {
                  setSelected(row.question_id);
                  // The transcript can be far from the card, so the keyboard goes along.
                  transcriptRef.current?.focus();
                }}
              />
            ))}
        </section>
        <TranscriptViewer
          attemptId={attemptId}
          sectionNo={sectionNo}
          selected={selectedResult}
          transcript={transcript.data}
          transcriptFailed={transcript.isError}
          ref={transcriptRef}
        />
      </div>
    </article>
  );
}

const listenButtonId = (questionId: string) => `listen-${questionId}`;

function FeedbackCard({
  row,
  prompt,
  item,
  switching,
  selected,
  lang,
  onListen,
}: {
  row: QuestionResult;
  prompt: string;
  item: FeedbackItem | undefined;
  switching: boolean;
  selected: boolean;
  lang: FeedbackLang;
  onListen: () => void;
}) {
  const explanation = item?.explanation;
  const headingId = `question-${row.question_id}`;
  return (
    <article className="rounded-xl border border-line/30 bg-surface p-5">
      <h2 id={headingId} className="font-bold">{prompt}</h2>
      <p className="mt-2 text-sm"><span className="text-muted">Your answer: </span>{answerText(row.response)}</p>
      <p className="text-sm"><span className="text-muted">Correct answer: </span>{correctText(row.correct_answer)}</p>
      {explanation ? (
        <div lang={lang} className={switching ? "opacity-60" : undefined}>
          <span lang="en" className="mt-3 inline-block rounded bg-brand-soft px-2 py-1 text-sm">
            {explanation.error_tag.replaceAll("_", " ")}
          </span>
          <p className="mt-3">{explanation.why_wrong}</p>
          <p className="mt-2 text-sm text-muted">
            {"where_in_passage" in explanation ? explanation.where_in_passage : explanation.where_in_audio}
          </p>
          <p className="mt-2 text-sm"><span className="font-semibold">Tip: </span>{explanation.tip}</p>
        </div>
      ) : (
        <p className="mt-3 text-muted">Explanation is being prepared.</p>
      )}
      <button
        id={listenButtonId(row.question_id)}
        type="button"
        aria-pressed={selected}
        aria-describedby={headingId}
        onClick={onListen}
        className="mt-4 rounded border border-line px-3 py-2 font-semibold"
      >
        Listen to the evidence
      </button>
    </article>
  );
}

function FeedbackLoading() {
  return (
    <div className="space-y-4">
      <p role="status" className="sr-only">Loading feedback…</p>
      <div className="h-10 w-48 animate-pulse rounded bg-slate-100" />
      <div className="h-48 animate-pulse rounded-xl bg-slate-100" />
    </div>
  );
}

function TranscriptViewer({
  attemptId,
  sectionNo,
  selected,
  transcript,
  transcriptFailed,
  ref,
}: {
  attemptId: string;
  sectionNo: number | undefined;
  selected: QuestionResult | undefined;
  transcript: SectionTranscript | undefined;
  transcriptFailed: boolean;
  ref: Ref<HTMLElement>;
}) {
  const evidenceRef = useRef<HTMLParagraphElement>(null);
  const rawEvidence = selected?.evidence;
  const evidence = rawEvidence && "start_s" in rawEvidence ? rawEvidence : undefined;
  const evidenceIndex = transcript && evidence ? evidenceLineIndex(transcript.segments, evidence) : -1;

  useEffect(() => {
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    evidenceRef.current?.scrollIntoView({ behavior: still ? "auto" : "smooth", block: "center" });
  }, [selected?.question_id, transcript, evidenceIndex]);

  if (!selected || !evidence || sectionNo === undefined) {
    return (
      <aside ref={ref} tabIndex={-1} aria-label="Transcript" className="rounded-xl border border-line/30 p-5 text-muted">
        Choose an answer to see its transcript evidence.
      </aside>
    );
  }

  const playWindow = evidenceWindow(evidence);
  return (
    <aside ref={ref} tabIndex={-1} className="space-y-4 rounded-xl border border-line/30 bg-surface p-5" aria-label="Transcript">
      <h2 className="text-lg font-bold">Transcript</h2>
      {transcriptFailed && <p role="alert">We couldn’t load the transcript. Please try again.</p>}
      {!transcript && !transcriptFailed && <p role="status">Loading transcript…</p>}
      {transcript?.segments.map((line, index) => (
        <TranscriptText
          key={`${line.start_s}-${line.end_s}`}
          line={line}
          quote={index === evidenceIndex ? evidence.quote : undefined}
          ref={index === evidenceIndex ? evidenceRef : undefined}
        />
      ))}
      <AudioPlayer
        key={selected.question_id}
        mode="practice"
        startAt={playWindow.startAt}
        loop={playWindow.loop}
        onStarted={() => undefined}
        onEnded={() => undefined}
        onError={() => undefined}
        fetchUrl={async () => {
          const { data } = await apiClient.GET("/api/v1/attempts/{id}/sections/{n}/audio", {
            params: { path: { id: attemptId, n: sectionNo } },
          });
          if (!data) throw new Error("audio_error");
          return data;
        }}
      />
      <button
        type="button"
        onClick={() => document.getElementById(listenButtonId(selected.question_id))?.focus()}
        className="rounded border border-line px-3 py-2 font-semibold"
      >
        Back to the answer
      </button>
    </aside>
  );
}

/** One transcript line. The evidence line is highlighted, with the quote marked when it is found. */
function TranscriptText({
  line,
  quote,
  ref,
}: {
  line: TranscriptLine;
  quote: string | undefined;
  ref: Ref<HTMLParagraphElement> | undefined;
}) {
  const range = quote === undefined ? null : quoteRange(line.text, quote);
  return (
    <p
      ref={ref}
      aria-current={quote === undefined ? undefined : "true"}
      className={quote === undefined ? "p-2" : "rounded bg-brand-soft p-2"}
    >
      <strong>{line.speaker}:</strong>{" "}
      {range ? (
        <>
          {line.text.slice(0, range[0])}
          <mark>{line.text.slice(range[0], range[1])}</mark>
          {line.text.slice(range[1])}
        </>
      ) : (
        line.text
      )}
    </p>
  );
}
