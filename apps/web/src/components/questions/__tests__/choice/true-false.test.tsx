// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { questionRendererRegistry, QuestionRenderer } from "../../registry";
import { TrueFalse } from "../../choice/true-false";
import type { QuestionGroup } from "../../types";

afterEach(cleanup);

function fixture(type: "true_false_not_given" | "yes_no_not_given"): QuestionGroup {
  const options = type === "true_false_not_given"
    ? [{ key: "TRUE", text: "True" }, { key: "FALSE", text: "False" }, { key: "NOT_GIVEN", text: "Not given" }]
    : [{ key: "YES", text: "Yes" }, { key: "NO", text: "No" }, { key: "NOT_GIVEN", text: "Not given" }];
  return { id: "group-1", type, instructions: "Choose an answer for each statement.", options, allow_reuse: false, image_key: null, n_correct: null, template: null, word_limit: null,
    questions: [{ id: "q1", number: 1, type, prompt: { statement: "The trial began in spring." } }, { id: "q2", number: 2, type, prompt: { statement: "The trial used three sites." } }] };
}

describe("Reading true/false and yes/no renderers", () => {
  it.each(["true_false_not_given", "yes_no_not_given"] as const)("registers %s and renders a labelled radio group for each statement", (type) => {
    const group = fixture(type);
    expect(questionRendererRegistry[type]).toBe(TrueFalse);
    render(<QuestionRenderer group={group} answers={{}} onChange={vi.fn()} disabled={false} />);
    expect(screen.getByText(group.instructions)).toBeTruthy();
    for (const question of group.questions) {
      const fieldset = screen.getByRole("group", { name: new RegExp(String(question.prompt.statement).replace(".", "\\.")) });
      expect(within(fieldset).getAllByRole("radio")).toHaveLength(3);
      for (const option of group.options ?? []) expect(within(fieldset).getByRole("radio", { name: option.text })).toBeTruthy();
    }
  });

  it.each(["true_false_not_given", "yes_no_not_given"] as const)("selects and clears %s independently with the exact choice payload", (type) => {
    const group = fixture(type);
    const onChange = vi.fn();
    const { rerender } = render(<QuestionRenderer group={group} answers={{ q2: { choice: "NOT_GIVEN" } }} onChange={onChange} disabled={false} />);
    const first = screen.getByRole("group", { name: /trial began/ });
    const second = screen.getByRole("group", { name: /three sites/ });
    fireEvent.click(within(first).getByRole("radio", { name: group.options![0].text }));
    expect(onChange).toHaveBeenCalledWith("q1", { choice: group.options![0].key });
    expect((within(second).getByRole("radio", { name: "Not given" }) as HTMLInputElement).checked).toBe(true);
    rerender(<QuestionRenderer group={group} answers={{ q1: { choice: group.options![0].key }, q2: { choice: "NOT_GIVEN" } }} onChange={onChange} disabled={false} />);
    fireEvent.click(within(first).getByRole("button", { name: /clear/i }));
    expect(onChange).toHaveBeenCalledWith("q1", { choice: "" });
  });

  it("disables every radio and clear control in read-only mode", () => {
    render(<QuestionRenderer group={fixture("true_false_not_given")} answers={{ q1: { choice: "TRUE" } }} onChange={vi.fn()} disabled />);
    expect(screen.getAllByRole("radio").every((item) => (item as HTMLInputElement).disabled)).toBe(true);
    expect(screen.getAllByRole("button").every((item) => (item as HTMLButtonElement).disabled)).toBe(true);
  });

  it("uses independently named native radio groups that can receive keyboard focus", () => {
    render(<QuestionRenderer group={fixture("true_false_not_given")} answers={{ q1: { choice: "TRUE" } }} onChange={vi.fn()} disabled={false} />);
    const first = within(screen.getByRole("group", { name: /trial began/ })).getAllByRole("radio") as HTMLInputElement[];
    const second = within(screen.getByRole("group", { name: /three sites/ })).getAllByRole("radio") as HTMLInputElement[];
    expect(new Set(first.map((radio) => radio.name)).size).toBe(1);
    expect(first[0].name).not.toBe(second[0].name);
    first[0].focus();
    expect(document.activeElement).toBe(first[0]);
    const clear = screen.getAllByRole("button", { name: "Clear answer" })[0];
    clear.focus();
    expect(document.activeElement).toBe(clear);
  });
});
