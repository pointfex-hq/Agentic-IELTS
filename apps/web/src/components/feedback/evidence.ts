import type { components } from "@/lib/api/schema";

type Evidence = components["schemas"]["Evidence"];
type TranscriptLine = components["schemas"]["TranscriptLine"];

/** Seconds of audio played before and after the evidence (L-40). */
export const EVIDENCE_PADDING_S = 3;

/**
 * The transcript line that holds the evidence, chosen by time, not by text.
 *
 * In the MVP `evidence.start_s`/`end_s` are the timings of the turn that contains the quote
 * (MASTER_CONTEXT §9), and the quote only has to match the transcript at a normalized fuzzy
 * score of 90 or more, so its exact text may not appear in any line. Takes the line where the
 * evidence starts, else the line that overlaps the evidence most. Returns -1 when no line does.
 */
export function evidenceLineIndex(lines: readonly TranscriptLine[], evidence: Evidence): number {
  const starting = lines.findIndex(
    (line) => line.start_s <= evidence.start_s && evidence.start_s < line.end_s,
  );
  if (starting !== -1) return starting;
  let best = -1;
  let bestOverlap = 0;
  lines.forEach((line, index) => {
    const overlap = Math.min(line.end_s, evidence.end_s) - Math.max(line.start_s, evidence.start_s);
    if (overlap > bestOverlap) {
      best = index;
      bestOverlap = overlap;
    }
  });
  return best;
}

const APOSTROPHES = /[‘’ʼ`´]/g;
const WORD_CHAR = /[\p{L}\p{N}']/u;

/** Lower-cased words of `text`, with the index in `text` where each normalized char came from. */
function normalize(text: string): { value: string; origin: number[] } {
  let value = "";
  const origin: number[] = [];
  const source = text.replace(APOSTROPHES, "'");
  for (let index = 0; index < source.length; index += 1) {
    const char = source[index];
    if (WORD_CHAR.test(char)) {
      if (char === "'") continue; // "it's" and "its" compare equal
      for (const lower of char.toLowerCase()) {
        value += lower;
        origin.push(index);
      }
    } else if (value && !value.endsWith(" ")) {
      value += " ";
      origin.push(index);
    }
  }
  if (value.endsWith(" ")) {
    value = value.slice(0, -1);
    origin.pop();
  }
  return { value, origin };
}

/**
 * Where `quote` appears in `text`, ignoring case, punctuation and apostrophes, as a
 * `[start, end)` range of `text`. Returns null when it does not appear.
 */
export function quoteRange(text: string, quote: string): [number, number] | null {
  const needle = normalize(quote).value;
  if (!needle) return null;
  const haystack = normalize(text);
  const found = haystack.value.indexOf(needle);
  if (found === -1) return null;
  const start = haystack.origin[found];
  const end = haystack.origin[found + needle.length - 1] + 1;
  return [start, end];
}

/** The practice player window: from 3 s before the evidence (not below 0) to 3 s after it. */
export function evidenceWindow(evidence: Evidence): { startAt: number; loop: { start: number; end: number } } {
  const start = Math.max(0, evidence.start_s - EVIDENCE_PADDING_S);
  return { startAt: start, loop: { start, end: evidence.end_s + EVIDENCE_PADDING_S } };
}

/**
 * `TextEvidence` offsets as a `[start, end)` range of the JavaScript string `text`.
 *
 * The API counts Unicode code points (Python), while JavaScript counts UTF-16 units, so one emoji
 * moves every later offset by one. An end after the text is cut to the text; returns null when
 * nothing of the text is left to mark.
 */
export function codePointRange(text: string, start: number, end: number): [number, number] | null {
  const points = Array.from(text);
  if (start < 0 || start >= points.length || end <= start) return null;
  const from = points.slice(0, start).join("").length;
  return [from, from + points.slice(start, end).join("").length];
}
