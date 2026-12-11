import { readFileSync } from "node:fs";
import { join } from "node:path";
import { Children, isValidElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { assetUrl } from "../../choice/assets";
import { MultiChoice, SingleChoice } from "../../choice/multiple-choice";
import { ChoiceSelectionGroup } from "../../choice/selection-group";
import type { ChoiceQuestionType, ChoiceRendererProps } from "../../choice/types";
import { QuestionRenderer, questionRendererRegistry } from "../../registry";
import type { QuestionGroup } from "../../types";

const kinds = [
  "mcq_single", "mcq_multi", "matching", "map_labelling", "plan_labelling", "diagram_labelling",
] as const satisfies readonly ChoiceQuestionType[];

function fixture(type: ChoiceQuestionType): QuestionGroup {
  const group = JSON.parse(readFileSync(
    join(process.cwd(), "../../libs/core/tests/fixtures", "valid_" + type + ".json"), "utf8",
  )) as QuestionGroup;
  return {
    ...group,
    questions: group.questions.map(({ id, number, prompt, type }) => ({ id, number, prompt, type })),
  };
}

function propsFor(type: ChoiceQuestionType) {
  const group = fixture(type);
  return {
    group,
    answers: {},
    onChange: vi.fn<ChoiceRendererProps["onChange"]>(),
    disabled: false,
  } satisfies ChoiceRendererProps;
}

function findElement<T>(tree: ReactNode, predicate: (element: ReactElement<T>) => boolean): ReactElement<T> | undefined {
  for (const node of Children.toArray(tree)) {
    if (!isValidElement<T & { children?: ReactNode }>(node)) continue;
    if (predicate(node)) return node;
    const nested = findElement<T>(node.props.children, predicate);
    if (nested) return nested;
  }
}

function optionInput(tree: ReactNode, key: string, questionId?: string) {
  const input = findElement<{
    option?: { key: string };
    name: string;
    disabled: boolean;
    checked: boolean;
    onChange: (checked: boolean) => void;
  }>(tree, (element) => element.props.option?.key === key && (
    questionId === undefined || element.props.name === "choice-" + questionId
  ));
  if (!input) throw new Error("Missing option " + key);
  return input;
}

function itemSelect(tree: ReactNode, questionId: string) {
  const select = findElement<{
    id: string;
    onChange: (event: { currentTarget: { value: string } }) => void;
  }>(tree, (element) => element.type === "select" && element.props.id === "choice-" + questionId);
  if (!select) throw new Error("Missing select for " + questionId);
  return select;
}

describe("choice renderer registry", () => {
  it.each(kinds)("registers and renders %s using the public fixture", (type) => {
    const props = propsFor(type);
    const markup = renderToStaticMarkup(<QuestionRenderer {...props} />);

    expect(questionRendererRegistry[type]).toBeTypeOf("function");
    expect(markup).toContain("<fieldset");
    expect(markup).not.toMatch(/correct_answer|accepted_answers|evidence/);
    if (type === "mcq_single" || type === "mcq_multi") {
      expect(markup).toContain(type === "mcq_single" ? 'type="radio"' : 'type="checkbox"');
      expect(markup).toContain(String(props.group.questions[0].prompt.stem));
    } else {
      expect(markup.match(/<select\b/g)).toHaveLength(props.group.questions.length);
      expect(markup.match(/aria-label="Letter options"/g)).toHaveLength(1);
    }
  });

  it("emits a single radio selection as a choice answer for that question", () => {
    const props = propsFor("mcq_single");
    const option = optionInput(SingleChoice(props), "B");
    option.props.onChange(false);
    expect(props.onChange).not.toHaveBeenCalled();
    option.props.onChange(true);
    expect(props.onChange).toHaveBeenCalledExactlyOnceWith(props.group.questions[0].id, { choice: "B" });
  });

  it("renders every single-choice question with independent radios and restored answers", () => {
    const props = propsFor("mcq_single");
    const [first] = props.group.questions;
    const second = {
      ...first,
      id: "f016a6e7-f1ca-4dab-a6c7-44a39eedb9d9",
      number: (first.number ?? 0) + 1,
      prompt: { stem: "What did Maya do next?" },
    };
    const state = {
      ...props,
      group: { ...props.group, questions: [first, second] },
      answers: { [first.id]: { choice: "A" }, [second.id]: { choice: "C" } },
    };
    const markup = renderToStaticMarkup(<QuestionRenderer {...state} />);
    expect(markup.match(/<fieldset\b/g)).toHaveLength(2);
    expect(markup).toContain(String(first.prompt.stem));
    expect(markup).toContain("What did Maya do next?");
    expect(markup).toContain('name="choice-' + first.id + '"');
    expect(markup).toContain('name="choice-' + second.id + '"');

    const tree = SingleChoice(state);
    expect(optionInput(tree, "A", first.id).props.checked).toBe(true);
    expect(optionInput(tree, "A", second.id).props.checked).toBe(false);
    expect(optionInput(tree, "C", second.id).props.checked).toBe(true);
    optionInput(tree, "B", second.id).props.onChange(true);
    expect(props.onChange).toHaveBeenCalledExactlyOnceWith(second.id, { choice: "B" });
  });

  it("places sorted letters into ascending question slots even when the group comes out of order", () => {
    const props = propsFor("mcq_multi");
    const [first, second] = props.group.questions;
    const leadingSlot = { ...second, prompt: { stem: "Choose two from the list." } };
    const state = {
      ...props,
      answers: { [first.id]: { choice: "D" }, [second.id]: { choice: "" } },
      group: { ...props.group, questions: [leadingSlot, first] },
    };
    const markup = renderToStaticMarkup(<QuestionRenderer {...state} />);
    expect(markup).toContain("Choose two from the list.");
    expect(markup).not.toContain(String(first.prompt.stem));
    expect(markup).toContain("1 / 2 selected");

    optionInput(MultiChoice(state), "B").props.onChange(true);

    expect(props.onChange).toHaveBeenNthCalledWith(1, first.id, { choice: "B" });
    expect(props.onChange).toHaveBeenNthCalledWith(2, second.id, { choice: "D" });
  });

  it("blocks a third selection and clears the trailing slot when an earlier letter is deselected", () => {
    const props = propsFor("mcq_multi");
    const [first, second] = props.group.questions;
    const state = { ...props, answers: { [first.id]: { choice: "B" }, [second.id]: { choice: "D" } } };
    const group = MultiChoice(state);
    expect(optionInput(group, "A").props.disabled).toBe(true);
    expect(optionInput(group, "B").props.disabled).toBe(false);
    optionInput(group, "A").props.onChange(true);
    expect(props.onChange).not.toHaveBeenCalled();

    optionInput(group, "B").props.onChange(false);
    expect(props.onChange).toHaveBeenNthCalledWith(1, first.id, { choice: "D" });
    expect(props.onChange).toHaveBeenNthCalledWith(2, second.id, { choice: "" });
  });

  it("does not emit redundant clears for missing or already empty multi-select slots", () => {
    const props = propsFor("mcq_multi");
    const [first, second] = props.group.questions;
    const state = { ...props, answers: { [second.id]: { choice: "" } } };
    const tree = MultiChoice(state);
    expect(optionInput(tree, "A").props.checked).toBe(false);
    optionInput(tree, "A").props.onChange(true);
    expect(props.onChange).toHaveBeenCalledExactlyOnceWith(first.id, { choice: "A" });
  });

  it("marks a reused matching option while leaving it selectable", () => {
    const props = propsFor("matching");
    const [first, second] = props.group.questions;
    const state = { ...props, answers: { [first.id]: { choice: "C" } } };
    const markup = renderToStaticMarkup(<QuestionRenderer {...state} />);
    expect(markup).toContain(">Used<");
    expect(markup).toContain("(used)");
    expect(markup).not.toContain('value="C" disabled');

    itemSelect(ChoiceSelectionGroup(state), second.id).props.onChange({ currentTarget: { value: "C" } });
    expect(props.onChange).toHaveBeenCalledExactlyOnceWith(second.id, { choice: "C" });

    const reusable = { ...state, group: { ...state.group, allow_reuse: true } };
    expect(renderToStaticMarkup(<QuestionRenderer {...reusable} />)).not.toContain("(used)");
  });

  it.each(["map_labelling", "plan_labelling", "diagram_labelling"] as const)(
    "shows the %s asset, prompt alt, zoom control, and one select per item",
    (type) => {
      const props = propsFor(type);
      const alt = "Public description of the labelled image";
      const [first, ...rest] = props.group.questions;
      const state = {
        ...props,
        answers: { [first.id]: { choice: "B" } },
        group: { ...props.group, questions: [{ ...first, prompt: { ...first.prompt, alt } }, ...rest] },
      };
      const markup = renderToStaticMarkup(<QuestionRenderer {...state} />);
      expect(markup).toContain('src="' + assetUrl(state.group.image_key) + '"');
      expect(markup).toContain('alt="' + alt + '"');
      expect(markup).toContain('aria-pressed="false"');
      expect(markup).toContain("2× zoom");
      expect(markup.match(/<select\b/g)).toHaveLength(props.group.questions.length);
      const select = itemSelect(ChoiceSelectionGroup(state), first.id);
      select.props.onChange({ currentTarget: { value: "A" } });
      expect(props.onChange).toHaveBeenNthCalledWith(1, first.id, { choice: "A" });
      select.props.onChange({ currentTarget: { value: "" } });
      expect(props.onChange).toHaveBeenNthCalledWith(2, first.id, { choice: "" });
    },
  );

  it("derives the image description from the item when the fixture has no explicit alt", () => {
    const props = propsFor("map_labelling");
    const markup = renderToStaticMarkup(<QuestionRenderer {...props} />);
    expect(markup).toContain('alt="Map for labelling: Café"');
  });

  it("persists a matching clear and does not mark an empty answer as used", () => {
    const props = propsFor("matching");
    const [first] = props.group.questions;
    const state = { ...props, answers: { [first.id]: { choice: "A" } } };
    const disabled = { ...state, disabled: true };
    const markup = renderToStaticMarkup(<QuestionRenderer {...disabled} />);
    expect(markup).toMatch(/<fieldset[^>]*disabled/);
    itemSelect(ChoiceSelectionGroup(disabled), first.id).props.onChange({ currentTarget: { value: "" } });
    expect(props.onChange).not.toHaveBeenCalled();

    itemSelect(ChoiceSelectionGroup(state), first.id).props.onChange({ currentTarget: { value: "" } });
    expect(props.onChange).toHaveBeenCalledExactlyOnceWith(first.id, { choice: "" });

    const cleared = { ...state, answers: { [first.id]: { choice: "" } } };
    const clearedMarkup = renderToStaticMarkup(<QuestionRenderer {...cleared} />);
    expect(clearedMarkup).not.toMatch(/>Used<|\(used\)/);
    expect(clearedMarkup).toContain('<option value="" selected="">Choose a letter</option>');
  });

  it("keeps image keys beneath the same-origin assets path", () => {
    expect(assetUrl("maps/park entrance.png")).toBe("/assets/maps/park%20entrance.png");
    for (const key of [null, "", "../park.png", "/park.png", "https://example.test/park.png", "maps\\park.png"]) {
      expect(assetUrl(key)).toBeNull();
    }
  });
});
