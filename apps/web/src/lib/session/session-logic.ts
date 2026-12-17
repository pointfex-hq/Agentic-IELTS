import type { components } from "@/lib/api/schema";

import type { Answer } from "@/components/questions/types";

export type { Answer };

export function answersByQuestion(saved: components["schemas"]["SavedAnswer"][]) {
  return Object.fromEntries(saved.map(({ question_id, response }) => [question_id, response])) as Record<string, Answer>;
}

export function unansweredQuestionIds(sections: components["schemas"]["AttemptSection"][], answers: Record<string, Answer>) {
  return sections.flatMap((section) => section.groups.flatMap((group) => group.questions))
    .filter((question) => !hasAnswer(answers[question.id]))
    .map((question) => question.id);
}

export function hasAnswer(answer: Answer | undefined) {
  return Boolean(answer && (("text" in answer && answer.text.trim()) || ("choice" in answer && answer.choice.trim())));
}

/** The section an exam may move to next: the first one after the furthest section started. */
export function nextSection(currentSection: number | null, sectionNos: number[]) {
  return [...sectionNos].sort((a, b) => a - b).find((n) => n > (currentSection ?? 0));
}

/**
 * Practice: any section. Exam (MASTER_CONTEXT §4): sections already started stay open for
 * answers (their audio does not play again), plus the next section in order. Moving on is
 * blocked while a section's audio is playing, because leaving would cut the audio off.
 */
export function canNavigateToSection(
  mode: components["schemas"]["AttemptState"]["mode"],
  currentSection: number | null,
  targetSection: number,
  sectionNos: number[],
  audioPlaying = false,
) {
  if (mode === "practice") return true;
  if (targetSection <= (currentSection ?? 0)) return true;
  return !audioPlaying && targetSection === nextSection(currentSection, sectionNos);
}

/** Exam questions can be answered once their section has started (server rule, §7). */
export function canAnswerSection(mode: components["schemas"]["AttemptState"]["mode"], currentSection: number | null, sectionNo: number) {
  return mode === "practice" || sectionNo <= (currentSection ?? 0);
}

export function secondsUntil(deadlineAt: string | null, now = Date.now()) {
  if (!deadlineAt) return null;
  return Math.max(0, Math.ceil((new Date(deadlineAt).getTime() - now) / 1000));
}

const deadlineMilestones = [[0, "time is up"], [10, "less than 10 seconds left"], [60, "less than 1 minute left"], [300, "less than 5 minutes left"]] as const;

/** What a screen reader hears about the exam timer. It changes at four moments, not every second. */
export function timerAnnouncement(seconds: number | null) {
  if (seconds === null) return "";
  return deadlineMilestones.find(([limit]) => seconds <= limit)?.[1] ?? "";
}

export function formatDuration(seconds: number | null) {
  if (seconds === null) return "No deadline";
  return `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
}
