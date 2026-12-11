import { readFileSync } from "node:fs";
import { join } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { CompletionInput } from "../../completion/text-input";
import { QuestionRenderer, questionRendererRegistry } from "../../registry";
import { completionQuestionTypes, questionRangeLabel, textAnswer, trimmedTextAnswer, wordLimitInstruction, type QuestionGroup, type QuestionRendererProps } from "../../types";

const fixtures = [
  "valid_form_completion.json",
  "valid_note_completion.json",
  "valid_table_completion.json",
  "valid_flow_chart_completion.json",
  "valid_summary_completion.json",
  "valid_sentence_completion.json",
  "valid_short_answer.json",
];

function loadFixture(name: string): QuestionGroup {
  return JSON.parse(readFileSync(join(process.cwd(), "../../libs/core/tests/fixtures", name), "utf8")) as QuestionGroup;
}

function propsFor(group: QuestionGroup): QuestionRendererProps & { onChange: ReturnType<typeof vi.fn<QuestionRendererProps["onChange"]>> } {
  return {
    group,
    answers: {},
    onChange: vi.fn<QuestionRendererProps["onChange"]>(),
    disabled: false,
  };
}

function count(markup: string, needle: string) {
  return markup.split(needle).length - 1;
}

type InputElement = React.ReactElement<{ onChange: (event: { target: { value: string } }) => void; onBlur: (event: { target: { value: string } }) => void }>;

function inputOf(props: QuestionRendererProps, index = 0) {
  return CompletionInput({ ...props, question: props.group.questions[index] }).props.children[2] as InputElement;
}

describe("completion renderer registry", () => {
  it.each(fixtures)("renders %s once with an accessible 200-character input per question", (fixture) => {
    const props = propsFor(loadFixture(fixture));
    const markup = renderToStaticMarkup(<QuestionRenderer {...props} />);
    for (const question of props.group.questions) {
      expect(markup).toContain(`Question ${question.number}:`);
      expect(count(markup, `id="answer-${question.id}"`)).toBe(1);
    }
    expect(count(markup, "<input")).toBe(props.group.questions.length);
    expect(count(markup, 'maxLength="200"')).toBe(props.group.questions.length);
    expect(markup).toContain('autoCapitalize="none"');
    expect(markup).toContain('autoCorrect="off"');
    expect(markup).toContain('spellCheck="false"');
    expect(markup).toContain(`aria-label="${questionRangeLabel(props.group)}"`);
  });

  it("shows each saved answer in its own input", () => {
    const group = loadFixture("valid_note_completion.json");
    const [first, second] = group.questions;
    const markup = renderToStaticMarkup(<QuestionRenderer {...propsFor(group)} answers={{ [first.id]: { text: "pulp" }, [second.id]: { text: "" } }} />);
    expect(markup).toContain('value="pulp"');
    expect(count(markup, 'value=""')).toBe(group.questions.length - 1);
  });

  it("maps every text-answer type and builds text-only answer payloads", () => {
    expect(Object.keys(questionRendererRegistry).filter((type) =>
      completionQuestionTypes.some((completionType) => completionType === type),
    )).toEqual([...completionQuestionTypes]);
    expect(textAnswer("pulp")).toEqual({ text: "pulp" });
    expect(trimmedTextAnswer("  pulp  ")).toEqual({ text: "pulp" });
  });

  it("shows the contract-derived word-limit instruction", () => {
    expect(wordLimitInstruction({ max_words: 1, allow_number: false })).toBe("ONE WORD ONLY");
    expect(wordLimitInstruction({ max_words: 1, allow_number: true })).toBe("ONE WORD AND/OR A NUMBER");
    expect(wordLimitInstruction({ max_words: 2, allow_number: false })).toBe("NO MORE THAN TWO WORDS");
    expect(wordLimitInstruction({ max_words: 3, allow_number: true })).toBe("NO MORE THAN THREE WORDS AND/OR A NUMBER");
  });

  it("emits the question's text answer while typing, trims on blur and clears with empty text", () => {
    const props = propsFor(loadFixture("valid_flow_chart_completion.json"));
    const second = props.group.questions[1];
    const input = inputOf(props, 1);
    input.props.onChange({ target: { value: "  pulp  " } });
    input.props.onBlur({ target: { value: "  pulp  " } });
    input.props.onBlur({ target: { value: "pulp" } });
    input.props.onChange({ target: { value: "" } });
    expect(props.onChange.mock.calls).toEqual([
      [second.id, { text: "  pulp  " }],
      [second.id, { text: "pulp" }],
      [second.id, { text: "" }],
    ]);
  });

  it("renders a template group's text once", () => {
    const group = loadFixture("valid_flow_chart_completion.json");
    const markup = renderToStaticMarkup(<QuestionRenderer {...propsFor(group)} />);
    expect(count(markup, "Collection and sorting")).toBe(1);
  });

  it("adds an input for a question the template does not place", () => {
    const group = loadFixture("valid_note_completion.json");
    const last = group.questions[group.questions.length - 1];
    const modified = { ...group, template: group.template?.replace(`{{Q:${last.id}}}`, "") ?? null };
    const markup = renderToStaticMarkup(<QuestionRenderer {...propsFor(modified)} />);
    expect(count(markup, `id="answer-${last.id}"`)).toBe(1);
  });

  it("keeps an unknown template placeholder visible without crashing", () => {
    const group = loadFixture("valid_note_completion.json");
    const modified = { ...group, template: `${group.template}\n- Unknown: {{Q:not-a-question}}` };
    expect(renderToStaticMarkup(<QuestionRenderer {...propsFor(modified)} />)).toContain("Missing question");
  });

  it("renders a visible error for an unregistered type", () => {
    const group = loadFixture("valid_note_completion.json");
    const unsupported = { ...group, type: "unknown" as QuestionGroup["type"] };
    expect(renderToStaticMarkup(<QuestionRenderer {...propsFor(unsupported)} />)).toContain("Unsupported question type: unknown");
  });

  it("keeps title and inline input when a table template has surrounding text", () => {
    const group = loadFixture("valid_table_completion.json");
    const tableWithoutFirstQuestion = group.template?.replace(`{{Q:${group.questions[0].id}}}`, "pilates");
    const modified = { ...group, template: `**Sports centre timetable**\n${tableWithoutFirstQuestion}\nMore details: {{Q:${group.questions[0].id}}}` };
    const markup = renderToStaticMarkup(<QuestionRenderer {...propsFor(modified)} />);
    expect(markup).toContain("Sports centre timetable");
    expect(markup).toContain("<table");
    expect(markup).toContain("More details:");
    expect(markup).toContain(`answer-${group.questions[0].id}`);
  });

  it("renders flow-chart boxes and arrows", () => {
    const markup = renderToStaticMarkup(<QuestionRenderer {...propsFor(loadFixture("valid_flow_chart_completion.json"))} />);
    expect(markup).toContain('aria-label="Flow chart"');
    expect(markup).toContain("↓");
    expect(markup).toContain("Collection and sorting");
  });
});
