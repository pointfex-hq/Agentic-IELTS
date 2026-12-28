// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { academicReadingFixture, generalReadingFixture } from "@/mocks/reading-fixture";

import { QuestionRenderer } from "../../registry";
import { wordLimitInstruction, type QuestionGroup } from "../../types";

afterEach(cleanup);

const groups: QuestionGroup[] = [academicReadingFixture, generalReadingFixture]
  .flatMap((attempt) => attempt.sections.flatMap((section): QuestionGroup[] => section.groups));

const types = [
  "sentence_completion", "summary_completion", "note_completion", "table_completion", "flow_chart_completion", "short_answer",
] as const;

function fixture(type: (typeof types)[number]) {
  const group = groups.find((item) => item.type === type);
  if (!group) throw new Error("Missing Reading fixture for " + type);
  return group;
}

function renderGroup(group: QuestionGroup, answers = {}) {
  const onChange = vi.fn();
  const { container } = render(<QuestionRenderer group={group} answers={answers} onChange={onChange} disabled={false} />);
  return { onChange, text: container.textContent ?? "" };
}

describe("completion renderers with Reading groups", () => {
  it.each(types)("renders %s with one labelled input per question and the word limit once", (type) => {
    const group = fixture(type);
    const { text } = renderGroup(group);
    expect(screen.getAllByRole("textbox")).toHaveLength(group.questions.length);
    for (const { number, prompt } of group.questions) {
      expect(screen.getByRole("textbox", { name: `Question ${number}: ${prompt.label}` })).toBeTruthy();
    }
    expect(screen.getAllByText(group.instructions)).toHaveLength(1);
    expect(text.toUpperCase().split(wordLimitInstruction(group.word_limit)!)).toHaveLength(2);
    expect(text).not.toMatch(/{{Q:|Missing question/);
  });

  it.each(types)("emits the empty text answer when a %s input is cleared", (type) => {
    const group = fixture(type);
    const [{ id }] = group.questions;
    const { onChange } = renderGroup(group, { [id]: { text: "felt pads" } });
    const input = screen.getAllByRole<HTMLInputElement>("textbox")[0];
    expect(input.value).toBe("felt pads");
    fireEvent.change(input, { target: { value: "" } });
    expect(onChange).toHaveBeenCalledExactlyOnceWith(id, { text: "" });
  });

  it("states the word limit and number allowance that the instructions leave out", () => {
    const group = { ...fixture("short_answer"), instructions: "Answer the questions." };
    renderGroup({ ...group, word_limit: { max_words: 2, allow_number: false } });
    expect(screen.getByText("NO MORE THAN TWO WORDS")).toBeTruthy();
    cleanup();
    renderGroup({ ...group, instructions: "Write no more than two words.", word_limit: { max_words: 2, allow_number: true } });
    expect(screen.getByText("NO MORE THAN TWO WORDS AND/OR A NUMBER")).toBeTruthy();
  });

  it("puts every table gap in the cell beside its row heading", () => {
    const group = fixture("table_completion");
    renderGroup(group);
    const rows = within(screen.getByRole("table")).getAllByRole("row");
    expect(rows).toHaveLength(group.questions.length + 1);
    for (const row of rows.slice(1)) {
      const cells = within(row).getAllByRole("cell");
      expect(cells).toHaveLength(2);
      expect(cells[0].textContent).not.toBe("");
      expect(within(cells[1]).getByRole("textbox")).toBeTruthy();
    }
  });

  it("draws one box per numbered flow-chart step", () => {
    const group = fixture("flow_chart_completion");
    renderGroup(group);
    const steps = [...screen.getByRole("group", { name: "Flow chart" }).children];
    expect(steps.map((step) => step.textContent?.slice(0, 2))).toEqual(["1.", "2.", "3.", "4."]);
    for (const step of steps) expect(within(step as HTMLElement).getByRole("textbox")).toBeTruthy();
  });

  it("keeps a long multi-paragraph summary in order with its gaps inline", () => {
    const group = fixture("summary_completion");
    const [first, second] = group.questions;
    const filler = "The volunteers checked each shelf and wrote a short note about its condition. ".repeat(12).trim();
    renderGroup({ ...group, questions: [first, second], template: `${filler} They used a {{Q:${first.id}}} first.\n\n${filler} Then came the {{Q:${second.id}}}.` });
    const [one, two] = screen.getAllByRole("textbox").map((input) => input.closest("p"));
    expect(one).not.toBe(two);
    expect(one?.textContent).toContain("They used a");
    expect(two?.textContent).toContain("Then came the");
  });
});
