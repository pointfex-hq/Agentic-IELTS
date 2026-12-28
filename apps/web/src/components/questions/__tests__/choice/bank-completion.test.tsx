// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { academicReadingFixture } from "@/mocks/reading-fixture";

import { BankCompletion } from "../../choice/bank-completion";
import { QuestionRenderer, questionRendererRegistry } from "../../registry";
import type { Answer, QuestionGroup } from "../../types";

afterEach(cleanup);

const groups: QuestionGroup[] = academicReadingFixture.sections.flatMap((section): QuestionGroup[] => section.groups);
const bank = groups.find(({ type }) => type === "summary_completion_bank")!;
const [first, second] = bank.questions;

function selects() {
  return screen.getAllByRole<HTMLSelectElement>("combobox");
}

describe("summary completion with a word bank", () => {
  it("is registered and replaces every placeholder with a labelled select inside the summary", () => {
    expect(questionRendererRegistry.summary_completion_bank).toBe(BankCompletion);
    const { container } = render(<QuestionRenderer group={bank} answers={{}} onChange={vi.fn()} disabled={false} />);

    expect(selects()).toHaveLength(bank.questions.length);
    expect(container.textContent).not.toContain("{{Q:");
    for (const { number, prompt } of bank.questions) {
      expect(screen.getByRole("combobox", { name: `Question ${number}: ${prompt.label}` })).toBeTruthy();
    }
    const summary = selects()[0].closest("p");
    expect(summary?.textContent).toContain("Start by checking the gauge against a");
    expect(within(summary!).getAllByRole("combobox")).toEqual(selects());
    expect(screen.getAllByText(bank.instructions)).toHaveLength(1);
  });

  it("lists the word bank once, in order and with its keys", () => {
    render(<QuestionRenderer group={bank} answers={{}} onChange={vi.fn()} disabled={false} />);
    const lists = screen.getAllByLabelText("Word bank");
    expect(lists).toHaveLength(1);
    expect(within(lists[0]).getAllByRole("term").map((term) => term.textContent)).toEqual(bank.options?.map(({ key }) => key));
    expect(within(lists[0]).getAllByRole("definition").map((word) => word.textContent)).toEqual(bank.options?.map(({ text }) => text));
  });

  it("emits the choice key for one slot and the empty choice when it is cleared", () => {
    const onChange = vi.fn();
    const { rerender } = render(<QuestionRenderer group={bank} answers={{}} onChange={onChange} disabled={false} />);
    fireEvent.change(selects()[1], { target: { value: "B" } });
    expect(onChange).toHaveBeenCalledExactlyOnceWith(second.id, { choice: "B" });

    onChange.mockClear();
    rerender(<QuestionRenderer group={bank} answers={{ [second.id]: { choice: "B" } }} onChange={onChange} disabled={false} />);
    expect(selects().map(({ value }) => value)).toEqual(["", "B", "", "", ""]);
    fireEvent.change(selects()[1], { target: { value: "" } });
    expect(onChange).toHaveBeenCalledExactlyOnceWith(second.id, { choice: "" });
  });

  it("hints at a used word in the bank and in the other gaps, and keeps it selectable", () => {
    const onChange = vi.fn();
    const answers = { [first.id]: { choice: "D" } };
    const { rerender } = render(<QuestionRenderer group={bank} answers={answers} onChange={onChange} disabled={false} />);
    expect(screen.getByText("Used").closest("dd")?.textContent).toContain("marker");
    expect(within(selects()[0]).getByRole("option", { name: "D – marker" })).toBeTruthy();
    const usedOption = within(selects()[1]).getByRole<HTMLOptionElement>("option", { name: "D – marker (used)" });
    expect(usedOption.disabled).toBe(false);
    fireEvent.change(selects()[1], { target: { value: "D" } });
    expect(onChange).toHaveBeenCalledExactlyOnceWith(second.id, { choice: "D" });

    rerender(<QuestionRenderer group={bank} answers={{ [first.id]: { choice: "" } }} onChange={onChange} disabled={false} />);
    expect(screen.queryByText("Used")).toBeNull();
    rerender(<QuestionRenderer group={{ ...bank, allow_reuse: true }} answers={answers} onChange={onChange} disabled={false} />);
    expect(screen.queryByText("Used")).toBeNull();
    expect(screen.queryByText(/\(used\)/)).toBeNull();
  });

  it("uses native selects in reading order that keep the keyboard focus after a choice", () => {
    function Harness() {
      const [answers, setAnswers] = useState<Record<string, Answer>>({});
      return <QuestionRenderer group={bank} answers={answers} onChange={(id, answer) => setAnswers((old) => ({ ...old, [id]: answer }))} disabled={false} />;
    }
    render(<Harness />);
    expect(selects().map(({ id }) => id)).toEqual(bank.questions.map(({ id }) => "choice-" + id));
    for (const select of selects()) {
      expect(select.tagName).toBe("SELECT");
      expect(select.tabIndex).toBe(0);
    }
    const select = selects()[0];
    select.focus();
    fireEvent.change(select, { target: { value: "C" } });
    expect(document.activeElement).toBe(selects()[0]);
    expect(selects()[0].value).toBe("C");
  });

  it("locks every select when disabled", () => {
    const onChange = vi.fn();
    render(<QuestionRenderer group={bank} answers={{ [first.id]: { choice: "A" } }} onChange={onChange} disabled />);
    expect(selects().every(({ disabled }) => disabled)).toBe(true);
    fireEvent.change(selects()[0], { target: { value: "" } });
    expect(onChange).not.toHaveBeenCalled();
  });

  it("still offers a select for a question the template does not place", () => {
    const template = bank.template!.replace(`{{Q:${first.id}}}`, "mark");
    render(<QuestionRenderer group={{ ...bank, template }} answers={{}} onChange={vi.fn()} disabled={false} />);
    expect(selects()).toHaveLength(bank.questions.length);
    expect(screen.queryByRole("textbox")).toBeNull();
  });
});
