// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { academicReadingFixture } from "@/mocks/reading-fixture";
import type { components } from "@/lib/api/schema";
import { ReadingSession } from "./reading-session";

type AttemptSection = components["schemas"]["AttemptSection"];
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/session/session-api", async (importOriginal) => ({ ...await importOriginal<typeof import("@/lib/session/session-api")>(), saveAnswers: vi.fn(async () => ({ kind: "saved" })) }));

const scrolled = vi.fn<(element: Element) => void>();
beforeEach(() => {
  scrolled.mockClear();
  Element.prototype.scrollIntoView = function () { scrolled(this); };
});
afterEach(cleanup);

const navigator = () => screen.getByRole("navigation", { name: "Question navigator" });
const numbered = (number: number) => within(navigator()).getByRole("button", { name: new RegExp(`^Question ${number},`) });
const sections: AttemptSection[] = academicReadingFixture.sections;
const all = sections.flatMap((section) => section.groups.flatMap((group) => group.questions.map((question) => ({ section, group, question }))));

it("lists questions 1 to 40 grouped by passage", () => {
  render(<ReadingSession attempt={academicReadingFixture} />);
  expect(within(navigator()).getAllByRole("button").map((button) => button.textContent)).toEqual(Array.from({ length: 40 }, (_, index) => String(index + 1)));
  const second = within(navigator()).getByRole("group", { name: "Passage 2 questions" });
  expect(within(second).getAllByRole("button")).toHaveLength(sections[1].groups.flatMap((group) => group.questions).length);
});

it("shows answered and flagged states, and keeps them across passages", () => {
  render(<ReadingSession attempt={academicReadingFixture} />);
  const { question } = all.find(({ group }) => group.type === "sentence_completion")!;
  const number = question.number!;
  expect(numbered(number).getAttribute("aria-label")).toBe(`Question ${number}, unanswered`);
  fireEvent.change(document.getElementById(`answer-${question.id}`)!, { target: { value: "moss" } });
  expect(numbered(number).getAttribute("aria-label")).toBe(`Question ${number}, answered`);
  const flag = screen.getByRole("button", { name: `Flag question ${number}` });
  fireEvent.click(flag);
  expect(flag.getAttribute("aria-pressed")).toBe("true");
  expect(numbered(number).getAttribute("aria-label")).toBe(`Question ${number}, answered, flagged`);
  fireEvent.click(screen.getByRole("button", { name: "Passage 3" }));
  expect(numbered(number).getAttribute("aria-label")).toBe(`Question ${number}, answered, flagged`);
  fireEvent.click(screen.getByRole("button", { name: "Passage 1" }));
  fireEvent.click(screen.getByRole("button", { name: `Flag question ${number}` }));
  expect(numbered(number).getAttribute("aria-label")).toBe(`Question ${number}, answered`);
});

it.each(all)("jumps to question $question.number ($group.type)", ({ section, group, question }) => {
  // Start in another passage, so that the jump also has to switch.
  render(<ReadingSession attempt={{ ...academicReadingFixture, current_section: section.section_no === 1 ? 2 : 1 }} />);
  fireEvent.click(numbered(question.number!));
  expect(screen.getByRole("button", { name: `Passage ${section.section_no}` }).getAttribute("aria-current")).toBe("page");
  expect(scrolled).toHaveBeenCalledTimes(1);
  const target = scrolled.mock.calls[0][0];
  expect(target.closest("[data-question-ids]")!.getAttribute("data-question-ids")).toBe(group.questions.map(({ id }) => id).join(" "));
  const own = document.querySelector(`[id$="${question.id}"], input[name$="${question.id}"]`);
  if (own) {
    expect(target === own || target.contains(own)).toBe(true);
    expect(document.activeElement).toBe(own);
  }
});

it("finds the question itself in every type that has one input per question", () => {
  const shared = ["mcq_multi"];
  for (const section of sections) {
    render(<ReadingSession attempt={{ ...academicReadingFixture, current_section: section.section_no }} />);
    for (const { group, question } of all.filter((item) => item.section === section && !shared.includes(item.group.type))) {
      const wrapper = document.querySelector(`[data-question-ids~="${question.id}"]`)!;
      if (within(wrapper as HTMLElement).queryByText(/^Unsupported question type/)) continue;
      expect(wrapper.querySelector(`[id$="${question.id}"], [name$="${question.id}"]`), group.type).toBeTruthy();
    }
    cleanup();
  }
});

it("scrolls the question pane, not the page, when the pane has its own scroll bar", () => {
  render(<ReadingSession attempt={academicReadingFixture} />);
  const { question } = all.find(({ group }) => group.type === "sentence_completion")!;
  const pane = screen.getByRole("region", { name: "Questions" });
  Object.defineProperties(pane, { scrollHeight: { value: 2000 }, clientHeight: { value: 500 } });
  document.getElementById(`answer-${question.id}`)!.getBoundingClientRect = () => ({ top: 900 }) as DOMRect;
  fireEvent.click(numbered(question.number!));
  expect(pane.scrollTop).toBe(650);
  expect(scrolled.mock.calls).toEqual([[pane]]);
});

it("still scrolls to a question when the answers are locked", () => {
  render(<ReadingSession attempt={{ ...academicReadingFixture, status: "submitted" }} />);
  fireEvent.click(numbered(20));
  expect(scrolled).toHaveBeenCalledTimes(1);
});
