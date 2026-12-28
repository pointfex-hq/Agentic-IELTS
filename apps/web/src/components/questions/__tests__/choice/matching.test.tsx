// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ReadingMatching } from "../../choice/matching";
import { QuestionRenderer, questionRendererRegistry } from "../../registry";
import type { Answer, QuestionGroup } from "../../types";

afterEach(cleanup);

const kinds = ["matching_headings", "matching_information", "matching_features", "matching_sentence_endings"] as const;

function fixture(type: (typeof kinds)[number]): QuestionGroup {
  const group = JSON.parse(readFileSync(
    join(process.cwd(), "../../libs/core/tests/fixtures", "valid_reading_" + type + ".json"), "utf8",
  )) as QuestionGroup;
  return { ...group, questions: group.questions.map(({ id, number, prompt, type }) => ({ id, number, prompt, type })) };
}

function show(group: QuestionGroup, answers: Record<string, Answer> = {}, disabled = false) {
  const onChange = vi.fn();
  render(<QuestionRenderer group={group} answers={answers} onChange={onChange} disabled={disabled} />);
  const selects = group.questions.map(({ number, prompt }) => (
    screen.getByRole<HTMLSelectElement>("combobox", { name: `${number}. ${String(prompt.item)}` })
  ));
  return { onChange, selects };
}

const optionTexts = (select: HTMLSelectElement) => [...select.options].map(({ text }) => text);
const optionList = () => screen.getByRole("list", { name: /^List of / });

describe.each(kinds)("%s renderer", (type) => {
  it("is registered and shows the instructions, one option list and one labelled control per item", () => {
    const group = fixture(type);
    expect(questionRendererRegistry[type]).toBe(ReadingMatching);
    const { selects } = show(group);

    expect(screen.getAllByText(group.instructions)).toHaveLength(1);
    expect(screen.getAllByRole("list", { name: /^List of / })).toHaveLength(1);
    expect(within(optionList()).getAllByRole("listitem").map((item) => item.textContent))
      .toEqual(group.options!.map(({ key, text }) => `${key} ${text}`));
    expect(optionList().compareDocumentPosition(selects[0]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    expect(screen.getAllByRole("combobox")).toEqual(selects);
    for (const select of selects) {
      expect([...select.options].map(({ value }) => value)).toEqual(["", ...group.options!.map(({ key }) => key)]);
    }
  });

  it("emits the exact key for one item and an empty choice to clear it", () => {
    const group = fixture(type);
    const [first, second] = group.questions;
    const key = group.options![1].key;
    const { onChange, selects } = show(group, { [second.id]: { choice: key } });
    expect(selects.map(({ value }) => value).slice(0, 2)).toEqual(["", key]);

    fireEvent.change(selects[0], { target: { value: group.options![0].key } });
    fireEvent.change(selects[1], { target: { value: "" } });
    expect(onChange.mock.calls).toEqual([[first.id, { choice: group.options![0].key }], [second.id, { choice: "" }]]);
  });

  it("hints at a used option without blocking it when reuse is not allowed", () => {
    const group = { ...fixture(type), allow_reuse: false };
    const [first, second] = group.questions;
    const { key, text } = group.options![0];
    const { onChange, selects } = show(group, { [first.id]: { choice: key }, [second.id]: { choice: "" } });

    expect(within(optionList()).getAllByText("Used")).toHaveLength(1);
    expect(within(optionList()).getAllByRole("listitem")[0].textContent).toBe(`${key} ${text} Used`);
    expect(optionTexts(selects[0]).filter((label) => label.endsWith("(used)"))).toEqual([]);
    expect(optionTexts(selects[1]).filter((label) => label.endsWith("(used)"))).toEqual([`${key} – ${text} (used)`]);

    expect([...selects[1].options].some((option) => option.disabled)).toBe(false);
    fireEvent.change(selects[1], { target: { value: key } });
    expect(onChange).toHaveBeenCalledExactlyOnceWith(second.id, { choice: key });
  });

  it("shows no used hint when reuse is allowed", () => {
    const group = { ...fixture(type), allow_reuse: true };
    show(group, { [group.questions[0].id]: { choice: group.options![0].key } });
    expect(screen.queryByText(/^Used$|\(used\)$/)).toBeNull();
  });

  it("disables every control when locked and keeps the saved answers visible", () => {
    const group = fixture(type);
    const key = group.options![0].key;
    const { selects } = show(group, { [group.questions[0].id]: { choice: key } }, true);
    expect(selects.every((select) => select.disabled)).toBe(true);
    expect(selects[0].value).toBe(key);
  });
});

it("labels headings items by paragraph and keeps the server's order of headings", () => {
  const group = fixture("matching_headings");
  const { selects } = show({ ...group, options: [...group.options!].reverse() });
  expect(screen.getByRole("combobox", { name: /Paragraph C$/ })).toBe(selects[1]);
  expect([...selects[0].options].map(({ value }) => value)).toEqual(["", "iv", "iii", "ii", "i"]);
  expect(within(optionList()).getAllByRole("listitem").map((item) => item.textContent?.split(" ")[0])).toEqual(["iv", "iii", "ii", "i"]);
});
