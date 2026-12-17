import { describe, expect, it } from "vitest";

import { canAnswerSection, canNavigateToSection, formatDuration, hasAnswer, nextSection, secondsUntil, timerAnnouncement, unansweredQuestionIds } from "../session-logic";
import type { components } from "@/lib/api/schema";

const sections = [1, 2, 3, 4];

describe("session logic", () => {
  it("lets an exam reach started sections and only the next one, never while audio plays", () => {
    expect(nextSection(null, sections)).toBe(1);
    expect(nextSection(2, sections)).toBe(3);
    expect(nextSection(4, sections)).toBeUndefined();
    expect(canNavigateToSection("exam", null, 1, sections)).toBe(true);
    expect(canNavigateToSection("exam", null, 2, sections)).toBe(false);
    expect(canNavigateToSection("exam", 2, 1, sections)).toBe(true);
    expect(canNavigateToSection("exam", 2, 3, sections)).toBe(true);
    expect(canNavigateToSection("exam", 2, 4, sections)).toBe(false);
    expect(canNavigateToSection("exam", 2, 3, sections, true)).toBe(false);
    expect(canNavigateToSection("exam", 2, 1, sections, true)).toBe(true);
    expect(canNavigateToSection("practice", 2, 4, sections, true)).toBe(true);
  });

  it("opens exam questions for answers only once their section has started", () => {
    expect(canAnswerSection("exam", null, 1)).toBe(false);
    expect(canAnswerSection("exam", 2, 2)).toBe(true);
    expect(canAnswerSection("exam", 2, 3)).toBe(false);
    expect(canAnswerSection("practice", null, 3)).toBe(true);
  });

  it("counts an empty or cleared answer as unanswered", () => {
    expect(hasAnswer(undefined)).toBe(false);
    expect(hasAnswer({ text: "  " })).toBe(false);
    expect(hasAnswer({ choice: "" })).toBe(false);
    expect(hasAnswer({ text: "pulp" })).toBe(true);
    expect(hasAnswer({ choice: "B" })).toBe(true);
    const section = {
      section_no: 1, instructions: "", started_at: null, deadline_at: null,
      groups: [{ questions: [{ id: "a" }, { id: "b" }, { id: "c" }] }],
    } as unknown as components["schemas"]["AttemptSection"];
    expect(unansweredQuestionIds([section], { a: { text: "x" }, b: { choice: "" } })).toEqual(["b", "c"]);
  });

  it("uses the server deadline and never displays a negative time", () => {
    expect(secondsUntil("2026-12-12T00:01:01.000Z", Date.parse("2026-12-12T00:00:00.000Z"))).toBe(61);
    expect(secondsUntil("2026-12-11T23:59:59.000Z", Date.parse("2026-12-12T00:00:00.000Z"))).toBe(0);
    expect(formatDuration(61)).toBe("01:01");
  });

  it("announces the exam timer at four moments only", () => {
    expect(timerAnnouncement(null)).toBe("");
    expect(timerAnnouncement(301)).toBe("");
    const spoken = Array.from({ length: 301 }, (_, passed) => timerAnnouncement(300 - passed));
    expect([...new Set(spoken)]).toEqual(["less than 5 minutes left", "less than 1 minute left", "less than 10 seconds left", "time is up"]);
  });
});
