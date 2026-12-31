"use client";

import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import type { components } from "@/lib/api/schema";
import { NotesPanel } from "./notes-panel";

type Passage = components["schemas"]["PassagePublic"];
type Span = { paragraph: string; start: number; end: number };
type ToolsState = { notes: string; size: "small" | "medium" | "large"; highlights: Record<string, Span[]> };
const empty: ToolsState = { notes: "", size: "medium", highlights: {} };
const fallback = new Map<string, string>();
const unavailable = new Set<string>();
const subscribers = new Set<() => void>();

function subscribe(listener: () => void) {
  subscribers.add(listener);
  const onStorage = (event: StorageEvent) => { if (event.key) fallback.delete(event.key); else fallback.clear(); listener(); };
  window.addEventListener("storage", onStorage);
  return () => { subscribers.delete(listener); window.removeEventListener("storage", onStorage); };
}

function read(key: string) {
  if (fallback.has(key)) return fallback.get(key)!;
  try { const value = window.localStorage.getItem(key) ?? ""; unavailable.delete(key); return value; } catch { unavailable.add(key); return ""; }
}

function write(key: string, value: string) {
  fallback.set(key, value);
  let persisted = true;
  try { window.localStorage.setItem(key, value); unavailable.delete(key); } catch { persisted = false; unavailable.add(key); }
  subscribers.forEach((listener) => listener());
  return persisted;
}

function parse(raw: string): ToolsState {
  try {
    const data: unknown = JSON.parse(raw);
    if (!data || typeof data !== "object") return empty;
    const value = data as Partial<ToolsState>;
    const highlights: Record<string, Span[]> = {};
    if (value.highlights && typeof value.highlights === "object") for (const [id, spans] of Object.entries(value.highlights)) {
      if (Array.isArray(spans)) highlights[id] = spans.filter((span): span is Span =>
        !!span && typeof span.paragraph === "string" && Number.isSafeInteger(span.start) && Number.isSafeInteger(span.end) && span.start >= 0 && span.end > span.start);
    }
    return { notes: typeof value.notes === "string" ? value.notes : "", size: value.size === "small" || value.size === "large" ? value.size : "medium", highlights };
  } catch { return empty; }
}

function selectedRanges(root: HTMLElement): Span[] {
  const selection = window.getSelection();
  if (!selection || selection.rangeCount === 0 || selection.isCollapsed) return [];
  const range = selection.getRangeAt(0);
  if (!root.contains(range.startContainer) || !root.contains(range.endContainer)) return [];
  return Array.from(root.querySelectorAll<HTMLElement>("[data-passage-text]")).flatMap((element) => {
    if (!range.intersectsNode(element)) return [];
    const offset = (node: Node, position: number, fallbackOffset: number) => {
      if (!element.contains(node)) return fallbackOffset;
      const before = document.createRange();
      before.selectNodeContents(element);
      before.setEnd(node, position);
      return before.toString().length;
    };
    const start = offset(range.startContainer, range.startOffset, 0);
    const end = offset(range.endContainer, range.endOffset, element.textContent?.length ?? 0);
    return end > start ? [{ paragraph: element.dataset.passageText!, start, end }] : [];
  });
}

function toggle(spans: Span[], selected: Span[]): Span[] {
  let result = [...spans];
  for (const part of selected) {
    const overlapping = result.filter((span) => span.paragraph === part.paragraph && span.start < part.end && span.end > part.start);
    const fullyCovered = overlapping.some((span) => span.start <= part.start && span.end >= part.end);
    result = result.filter((span) => !overlapping.includes(span));
    if (fullyCovered) {
      for (const span of overlapping) {
        if (span.start < part.start) result.push({ ...span, end: part.start });
        if (span.end > part.end) result.push({ ...span, start: part.end });
      }
    } else {
      result.push({ ...part, start: Math.min(part.start, ...overlapping.map((span) => span.start)), end: Math.max(part.end, ...overlapping.map((span) => span.end)) });
    }
  }
  return result;
}

function marked(text: string, spans: Span[]): ReactNode {
  const valid = spans.filter((span) => span.start < text.length && span.end <= text.length).sort((a, b) => a.start - b.start);
  const pieces: ReactNode[] = [];
  let position = 0;
  for (const span of valid) {
    if (span.start < position) continue;
    pieces.push(text.slice(position, span.start), <mark key={`${span.start}-${span.end}`} className="bg-yellow-200 text-ink">{text.slice(span.start, span.end)}</mark>);
    position = span.end;
  }
  pieces.push(text.slice(position));
  return pieces;
}

export function PassageTools({ attemptId, passage }: { attemptId: string; passage: Passage }) {
  const key = `agentic-ielts:reading-tools:${attemptId}`;
  const raw = useSyncExternalStore(subscribe, () => read(key), () => "");
  const state = parse(raw);
  const [notice, setNotice] = useState("");
  const textRef = useRef<HTMLDivElement>(null);
  const keyboardRef = useRef<HTMLTextAreaElement>(null);
  const [keyboardParagraph, setKeyboardParagraph] = useState<{ label: string; text: string } | null>(null);
  useEffect(() => { if (keyboardParagraph) keyboardRef.current?.focus(); }, [keyboardParagraph]);
  const update = (next: ToolsState) => {
    const persisted = write(key, JSON.stringify(next));
    setNotice(persisted ? "Saved on this device." : "Browser storage is unavailable. Changes will be lost after reloading.");
    return persisted;
  };
  const applySelection = () => {
    const selection = textRef.current ? selectedRanges(textRef.current) : [];
    if (!selection.length) { setNotice("Select passage text first."); return; }
    const persisted = update({ ...state, highlights: { ...state.highlights, [passage.id]: toggle(state.highlights[passage.id] ?? [], selection) } });
    window.getSelection()?.removeAllRanges();
    if (persisted) setNotice("Highlight updated and saved on this device.");
  };
  const applyKeyboardSelection = () => {
    const field = keyboardRef.current;
    if (!field || !keyboardParagraph || field.selectionStart === field.selectionEnd) {
      setNotice("Select text in the keyboard selection field first.");
      return;
    }
    const selection = [{ paragraph: keyboardParagraph.label, start: field.selectionStart, end: field.selectionEnd }];
    const persisted = update({ ...state, highlights: { ...state.highlights, [passage.id]: toggle(state.highlights[passage.id] ?? [], selection) } });
    if (persisted) setNotice("Highlight updated and saved on this device.");
  };
  const sizes = { small: "text-sm", medium: "text-base", large: "text-lg" } as const;
  return <section aria-label="Passage" tabIndex={0} className="min-w-0 overflow-y-auto rounded border border-line p-4 focus-visible:outline-[3px] focus-visible:outline-offset-[3px] focus-visible:outline-focus min-[900px]:max-h-[70vh]">
    <div role="group" aria-label="Passage tools" className="mb-4 flex flex-wrap gap-2">
      <button type="button" onMouseDown={(event) => event.preventDefault()} onClick={applySelection} className="min-h-11 rounded border border-line px-3 py-2">Toggle highlight</button>
      {(["small", "medium", "large"] as const).map((size) => <button key={size} type="button" aria-pressed={state.size === size} onClick={() => update({ ...state, size })} className="min-h-11 rounded border border-line px-3 py-2 aria-pressed:bg-brand-soft">{size[0].toUpperCase() + size.slice(1)} text</button>)}
    </div>
    <p className="text-sm text-muted">Select passage text to toggle its highlight. To use the keyboard, choose a paragraph, select text with Shift and arrow keys, then activate Apply keyboard highlight.</p>
    <p role="status" className="text-sm text-ink">{unavailable.has(key) ? "Browser storage is unavailable. Changes will be lost after reloading." : notice}</p>
    {keyboardParagraph && <div className="my-3 rounded border border-line p-3">
      <label htmlFor="keyboard-passage-selection">Select text in paragraph {keyboardParagraph.label}</label>
      <textarea id="keyboard-passage-selection" ref={keyboardRef} readOnly value={keyboardParagraph.text} rows={5} className="block w-full rounded border border-line p-2" />
      <button type="button" onClick={applyKeyboardSelection} className="min-h-11 rounded border border-line px-3 py-2">Apply keyboard highlight</button>
      <button type="button" onClick={() => setKeyboardParagraph(null)} className="min-h-11 rounded border border-line px-3 py-2">Close keyboard selection</button>
    </div>}
    <NotesPanel value={state.notes} onChange={(notes) => update({ ...state, notes })} />
    <div ref={textRef} className={sizes[state.size]} onMouseUp={() => { const selection = window.getSelection(); if (selection && !selection.isCollapsed) applySelection(); }}>
      <h2 className="mt-4 text-xl font-bold">{passage.title}</h2>
      {passage.texts.map((text, index) => <div key={index} className="mt-4 space-y-4">
        {text.heading && <h3 className="font-bold">{text.heading}</h3>}
        {text.paragraphs.map((paragraph) => <p key={paragraph.label}><strong className="mr-3">{paragraph.label}</strong><button type="button" onClick={() => setKeyboardParagraph({ label: paragraph.label, text: paragraph.text })} className="min-h-11 rounded border border-line px-2" aria-label={`Keyboard selection for paragraph ${paragraph.label}`}>Select with keyboard</button> <span data-passage-text={paragraph.label}>{marked(paragraph.text, (state.highlights[passage.id] ?? []).filter((span) => span.paragraph === paragraph.label))}</span></p>)}
      </div>)}
    </div>
  </section>;
}
