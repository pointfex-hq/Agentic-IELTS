import type { ReactNode } from "react";
import { ScrollRegion } from "@/components/scroll-region";

import { questionRangeLabel, type QuestionRendererProps } from "../types";
import { GroupInstructions } from "./group-instructions";
import { CompletionInput } from "./text-input";

const placeholder = /{{Q:([^}]+)}}/g;

function questionForId(group: QuestionRendererProps["group"], id: string) {
  return group.questions.find((question) => question.id === id);
}

function safeMarkdownText(text: string, key: string): ReactNode[] {
  return text.split("**").map((part, index) => index % 2 === 1 ? <strong key={`${key}-${index}`}>{part}</strong> : part);
}

function inlineContent(text: string, props: QuestionRendererProps): ReactNode[] {
  const parts: ReactNode[] = [];
  let cursor = 0;
  let match: RegExpExecArray | null;
  placeholder.lastIndex = 0;
  while ((match = placeholder.exec(text)) !== null) {
    if (match.index > cursor) parts.push(...safeMarkdownText(text.slice(cursor, match.index), `text-${cursor}`));
    const placeholderQuestion = questionForId(props.group, match[1]);
    if (!placeholderQuestion) {
      parts.push(<span key={`missing-${match.index}`} className="rounded bg-red-100 px-1 text-red-800" role="alert">Missing question</span>);
    } else {
      parts.push(<CompletionInput key={placeholderQuestion.id} question={placeholderQuestion} answers={props.answers} onChange={props.onChange} disabled={props.disabled} />);
    }
    cursor = placeholder.lastIndex;
  }
  if (cursor < text.length) parts.push(...safeMarkdownText(text.slice(cursor), `text-${cursor}`));
  return parts;
}

/** Questions the template has no placeholder for, so they still get an input. */
function unplacedQuestions(template: string, group: QuestionRendererProps["group"]) {
  const placed = new Set([...template.matchAll(placeholder)].map((match) => match[1]));
  return group.questions.filter((question) => !placed.has(question.id));
}

function TemplateBody({ template, props, flowChart }: { template: string; props: QuestionRendererProps; flowChart?: boolean }) {
  const lines = template.split("\n");
  const isTable = lines.some((line) => line.trim().startsWith("|"));

  const renderTextLine = (line: string, index: number) => {
    if (line.startsWith("## ")) return <h2 key={index} className="text-lg font-bold text-ink">{line.slice(3)}</h2>;
    if (line.startsWith("- ")) return <p key={index} className="pl-4 before:mr-2 before:content-['•']">{inlineContent(line.slice(2), props)}</p>;
    return <p key={index}>{inlineContent(line, props)}</p>;
  };

  const renderTable = (tableLines: string[], key: number) => {
    const rows = tableLines.filter((line) => !/^\|?\s*:?-{3,}/.test(line.trim()));
    return <ScrollRegion key={key} label={`${questionRangeLabel(props.group)} table`}><table className="w-full border-collapse text-left"><tbody>{rows.map((row, rowIndex) => {
      const cells = row.split("|").slice(1, -1);
      const Cell = rowIndex === 0 ? "th" : "td";
      return <tr key={rowIndex} className="border-b border-line">{cells.map((cell, cellIndex) => <Cell key={cellIndex} className="p-2 align-middle">{inlineContent(cell.trim(), props)}</Cell>)}</tr>;
    })}</tbody></table></ScrollRegion>;
  };

  if (flowChart) {
    return <div role="group" className="space-y-2" aria-label="Flow chart">{lines.filter(Boolean).map((line, index) => line === "↓" ? <div key={`${line}-${index}`} aria-hidden="true" className="text-center text-2xl text-brand">↓</div> : <div key={`${line}-${index}`} className="rounded border border-line bg-surface p-3">{inlineContent(line, props)}</div>)}</div>;
  }

  if (isTable) {
    const content: ReactNode[] = [];
    for (let index = 0; index < lines.length;) {
      if (!lines[index].trim().startsWith("|")) {
        if (lines[index]) content.push(renderTextLine(lines[index], index));
        index += 1;
        continue;
      }
      const start = index;
      while (index < lines.length && lines[index].trim().startsWith("|")) index += 1;
      content.push(renderTable(lines.slice(start, index), start));
    }
    return <div className="space-y-2">{content}</div>;
  }

  return <div className="space-y-2">{lines.filter(Boolean).map(renderTextLine)}</div>;
}

export function TemplateCompletion(props: QuestionRendererProps) {
  const template = props.group.template;
  const unplaced = template ? unplacedQuestions(template, props.group) : props.group.questions;
  return <section className="space-y-3" aria-label={questionRangeLabel(props.group)}>
    <GroupInstructions group={props.group} />
    {template ? <TemplateBody template={template} props={props} flowChart={props.group.type === "flow_chart_completion"} /> : <p role="alert" className="rounded border border-line p-3 text-muted">This completion question has no template.</p>}
    {unplaced.map((question) => <p key={question.id}><CompletionInput question={question} answers={props.answers} onChange={props.onChange} disabled={props.disabled} /></p>)}
  </section>;
}
