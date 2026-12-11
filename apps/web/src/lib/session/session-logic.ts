import type { components } from "@/lib/api/schema";

export type Answer = components["schemas"]["TextAnswer"] | components["schemas"]["ChoiceAnswer"];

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

export function canNavigateToSection(mode: components["schemas"]["AttemptState"]["mode"], currentSection: number | null, targetSection: number) {
  return mode === "practice" || targetSection === currentSection;
}

export function secondsUntil(deadlineAt: string | null, now = Date.now()) {
  if (!deadlineAt) return null;
  return Math.max(0, Math.ceil((new Date(deadlineAt).getTime() - now) / 1000));
}

export function formatDuration(seconds: number | null) {
  if (seconds === null) return "No deadline";
  return `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
}
