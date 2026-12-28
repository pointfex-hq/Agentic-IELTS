// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { academicReadingFixture } from "@/mocks/reading-fixture";
import { QuestionPane } from "./question-pane";

afterEach(cleanup);

it("connects a real group renderer to answers and respects the lock", () => {
  const original = academicReadingFixture.sections[0];
  const group = original.groups.find((item) => item.type === "sentence_completion")!;
  const change = vi.fn();
  const { rerender } = render(<QuestionPane section={{ ...original, groups: [group] }} answers={{}} onChange={change} disabled={false} />);
  const input = screen.getAllByRole("textbox")[0];
  fireEvent.change(input, { target: { value: "moss" } });
  expect(change).toHaveBeenCalled();
  rerender(<QuestionPane section={{ ...original, groups: [group] }} answers={{}} onChange={change} disabled />);
  expect(screen.getAllByRole("textbox").every((item) => (item as HTMLInputElement).disabled)).toBe(true);
});

it.each(["summary_completion_bank", "diagram_label_completion"] as const)("shows the %s instructions exactly once", (type) => {
  const section = academicReadingFixture.sections[2];
  const group = section.groups.find((item) => item.type === type)!;
  render(<QuestionPane section={{ ...section, groups: [group] }} answers={{}} onChange={vi.fn()} disabled={false} />);
  expect(screen.getAllByText(group.instructions)).toHaveLength(1);
  expect(screen.queryAllByText("Unsupported question type: " + type)).toHaveLength(type === "diagram_label_completion" ? 1 : 0);
});

it.each(["true_false_not_given", "yes_no_not_given"] as const)("shows the %s instructions exactly once", (type) => {
  const section = academicReadingFixture.sections.find(({ groups }) => groups.some((item) => item.type === type))!;
  const group = section.groups.find((item) => item.type === type)!;
  render(<QuestionPane section={{ ...section, groups: [group] }} answers={{}} onChange={vi.fn()} disabled={false} />);
  expect(screen.getAllByText(group.instructions)).toHaveLength(1);
});

it.each(["matching_headings", "matching_information", "matching_features", "matching_sentence_endings"] as const)("shows the %s instructions exactly once", (type) => {
  const section = academicReadingFixture.sections[0];
  const group = { ...section.groups.find((item) => item.type === "matching_headings")!, type };
  render(<QuestionPane section={{ ...section, groups: [group] }} answers={{}} onChange={vi.fn()} disabled={false} />);
  expect(screen.getAllByText(group.instructions)).toHaveLength(1);
  expect(screen.getAllByRole("combobox")).toHaveLength(group.questions.length);
});

it("contains the visually hidden labels of its inputs, which would otherwise stretch the page", () => {
  const section = academicReadingFixture.sections[0];
  render(<QuestionPane section={section} answers={{}} onChange={vi.fn()} disabled={false} />);
  // `sr-only` is position: absolute. jsdom has no layout; e2e/reading.pw.ts measures the page itself.
  expect(screen.getByRole("region", { name: "Questions" }).classList).toContain("relative");
});
