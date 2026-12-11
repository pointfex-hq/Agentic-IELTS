import { readFileSync } from "node:fs";
import { join } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { CompletionInput } from "../../completion/text-input";
import { QuestionRenderer, questionRendererRegistry } from "../../registry";
import { completionQuestionTypes, textAnswer, trimmedTextAnswer, wordLimitInstruction, type QuestionGroup, type QuestionRendererProps } from "../../types";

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

function propsFor(group: QuestionGroup): QuestionRendererProps {
  return {
    group,
    question: group.questions[0],
    value: { text: "" },
    onChange: vi.fn(),
    disabled: false,
  };
}

describe("completion renderer registry", () => {
  it.each(fixtures)("renders %s with an accessible 200-character input", (fixture) => {
    const props = propsFor(loadFixture(fixture));
    const markup = renderToStaticMarkup(<QuestionRenderer {...props} />);
    expect(markup).toContain(`Question ${props.question.number}`);
    expect(markup).toContain('maxLength="200"');
    expect(markup).toContain('autoCapitalize="none"');
    expect(markup).toContain('autoCorrect="off"');
    expect(markup).toContain('spellCheck="false"');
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

  it("emits text answers while typing and trims them on blur", () => {
    const props = propsFor(loadFixture("valid_flow_chart_completion.json"));
    const input = CompletionInput(props).props.children[2] as React.ReactElement<{ onChange: (event: { target: { value: string } }) => void; onBlur: (event: { target: { value: string } }) => void }>;
    input.props.onChange({ target: { value: "  pulp  " } });
    input.props.onBlur({ target: { value: "  pulp  " } });
    expect(props.onChange).toHaveBeenNthCalledWith(1, { text: "  pulp  " });
    expect(props.onChange).toHaveBeenNthCalledWith(2, { text: "pulp" });
  });

  it("keeps an unknown template placeholder visible without crashing", () => {
    const group = loadFixture("valid_note_completion.json");
    const modified = { ...group, template: `${group.template}\n- Unknown: {{Q:not-a-question}}` };
    expect(renderToStaticMarkup(<QuestionRenderer {...propsFor(modified)} />)).toContain("Missing question");
  });

  it("renders a visible error for an unregistered type", () => {
    const group = loadFixture("valid_note_completion.json");
    const unsupported = { ...group.questions[0], type: "unknown" as QuestionGroup["type"] };
    expect(renderToStaticMarkup(<QuestionRenderer {...{ ...propsFor(group), question: unsupported }} />)).toContain("Unsupported question type: unknown");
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
