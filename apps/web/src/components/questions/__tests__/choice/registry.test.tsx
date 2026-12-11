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
    question: group.questions[0],
    value: undefined,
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

function optionInput(tree: ReactNode, key: string) {
  const input = findElement<{
    option?: { key: string };
    disabled: boolean;
    checked: boolean;
    onChange: (checked: boolean) => void;
  }>(tree, (element) => element.props.option?.key === key);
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
      expect(markup).toContain(String(props.question.prompt.stem));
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
    expect(props.onChange).toHaveBeenCalledExactlyOnceWith({ choice: "B" }, props.question.id);
  });

  it("places sorted letters into ascending question slots even when the group comes out of order", () => {
    const props = propsFor("mcq_multi");
    const [first, second] = props.group.questions;
    const state = { ...props, value: { choice: "D" }, group: { ...props.group, questions: [second, first] } };

    optionInput(MultiChoice(state), "B").props.onChange(true);

    expect(props.onChange).toHaveBeenNthCalledWith(1, { choice: "B" }, first.id);
    expect(props.onChange).toHaveBeenNthCalledWith(2, { choice: "D" }, second.id);
  });

  it("blocks a third selection and clears the trailing slot when an earlier letter is deselected", () => {
    const props = propsFor("mcq_multi");
    const [first, second] = props.group.questions;
    const state = { ...props, value: { choice: "B" }, answers: { [second.id]: { choice: "D" } } };
    const group = MultiChoice(state);
    expect(optionInput(group, "A").props.disabled).toBe(true);
    expect(optionInput(group, "B").props.disabled).toBe(false);
    optionInput(group, "A").props.onChange(true);
    expect(props.onChange).not.toHaveBeenCalled();

    optionInput(group, "B").props.onChange(false);
    expect(props.onChange).toHaveBeenNthCalledWith(1, { choice: "D" }, first.id);
    expect(props.onChange).toHaveBeenNthCalledWith(2, undefined, second.id);
  });

  it("marks a reused matching option while leaving it selectable", () => {
    const props = propsFor("matching");
    const second = props.group.questions[1];
    const state = { ...props, value: { choice: "C" } };
    const markup = renderToStaticMarkup(<QuestionRenderer {...state} />);
    expect(markup).toContain(">Used<");
    expect(markup).toContain("(used)");
    expect(markup).not.toContain('value="C" disabled');

    itemSelect(ChoiceSelectionGroup(state), second.id).props.onChange({ currentTarget: { value: "C" } });
    expect(props.onChange).toHaveBeenCalledExactlyOnceWith({ choice: "C" }, second.id);

    const reusable = { ...state, group: { ...state.group, allow_reuse: true } };
    expect(renderToStaticMarkup(<QuestionRenderer {...reusable} />)).not.toContain("(used)");
  });

  it.each(["map_labelling", "plan_labelling", "diagram_labelling"] as const)(
    "shows the %s asset, prompt alt, zoom control, and one select per item",
    (type) => {
      const props = propsFor(type);
      const alt = "Public description of the labelled image";
      const state = { ...props, question: { ...props.question, prompt: { ...props.question.prompt, alt } } };
      const markup = renderToStaticMarkup(<QuestionRenderer {...state} />);
      expect(markup).toContain('src="' + assetUrl(state.group.image_key) + '"');
      expect(markup).toContain('alt="' + alt + '"');
      expect(markup).toContain('aria-pressed="false"');
      expect(markup).toContain("2× zoom");
      expect(markup.match(/<select\b/g)).toHaveLength(props.group.questions.length);
      itemSelect(ChoiceSelectionGroup(state), props.question.id).props.onChange({ currentTarget: { value: "A" } });
      expect(props.onChange).toHaveBeenCalledExactlyOnceWith({ choice: "A" }, props.question.id);
    },
  );

  it("derives the image description from the item when the fixture has no explicit alt", () => {
    const props = propsFor("map_labelling");
    const markup = renderToStaticMarkup(<QuestionRenderer {...props} />);
    expect(markup).toContain('alt="Map for labelling: Café"');
  });

  it("ignores edits when disabled and clears a choice locally with no invalid payload", () => {
    const props = propsFor("matching");
    const disabled = { ...props, disabled: true };
    const markup = renderToStaticMarkup(<QuestionRenderer {...disabled} />);
    expect(markup).toMatch(/<fieldset[^>]*disabled/);
    itemSelect(ChoiceSelectionGroup(disabled), props.question.id).props.onChange({ currentTarget: { value: "A" } });
    expect(props.onChange).not.toHaveBeenCalled();

    itemSelect(ChoiceSelectionGroup(props), props.question.id).props.onChange({ currentTarget: { value: "" } });
    expect(props.onChange).toHaveBeenCalledExactlyOnceWith(undefined, props.question.id);
  });

  it("keeps image keys beneath the same-origin assets path", () => {
    expect(assetUrl("maps/park entrance.png")).toBe("/assets/maps/park%20entrance.png");
    for (const key of [null, "", "../park.png", "/park.png", "https://example.test/park.png", "maps\\park.png"]) {
      expect(assetUrl(key)).toBeNull();
    }
  });
});
