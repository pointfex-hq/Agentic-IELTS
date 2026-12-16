import { describe, expect, it } from "vitest";

import { evidenceLineIndex, evidenceWindow, quoteRange } from "./evidence";

const lines = [
  { start_s: 0, end_s: 10, speaker: "Guide", text: "Welcome! Park behind the hall, please." },
  { start_s: 10, end_s: 12, speaker: "Guide", text: "Tuesday is our busiest day." },
  { start_s: 12, end_s: 17, speaker: "Guide", text: "The tour? It's on Tuesday, the 13th, at ten." },
  { start_s: 17, end_s: 20, speaker: "Guide", text: "Tickets for the 13th sell out fast." },
];

describe("evidenceLineIndex", () => {
  it("picks the line where the evidence starts, even when the quote is in other lines too", () => {
    expect(evidenceLineIndex(lines, { start_s: 12, end_s: 17, quote: "13th" })).toBe(2);
    expect(evidenceLineIndex(lines, { start_s: 10, end_s: 12, quote: "Tuesday" })).toBe(1);
  });

  it("falls back to the line that overlaps the evidence most", () => {
    const gappy = [
      { start_s: 0, end_s: 4, speaker: "A", text: "First." },
      { start_s: 6, end_s: 9, speaker: "B", text: "Second." },
    ];
    expect(evidenceLineIndex(gappy, { start_s: 5, end_s: 8.5, quote: "Second" })).toBe(1);
    expect(evidenceLineIndex(gappy, { start_s: 30, end_s: 31, quote: "Gone" })).toBe(-1);
  });
});

describe("quoteRange", () => {
  it("finds the quote despite case, punctuation and apostrophes", () => {
    const text = lines[2].text;
    const range = quoteRange(text, "its on tuesday the 13th");
    expect(range).not.toBeNull();
    expect(text.slice(...(range ?? [0, 0]))).toBe("It's on Tuesday, the 13th");
    const curly = "It’s on Tuesday, the 13th.";
    expect(curly.slice(...(quoteRange(curly, "It's on Tuesday the 13th") ?? [0, 0]))).toBe("It’s on Tuesday, the 13th");
  });

  it("returns null when the quote is not in the line", () => {
    expect(quoteRange(lines[0].text, "park behind the community hall")).toBeNull();
    expect(quoteRange(lines[0].text, "...")).toBeNull();
  });
});

describe("evidenceWindow", () => {
  it("plays from 3 s before the evidence to 3 s after it, never before 0", () => {
    expect(evidenceWindow({ start_s: 12.5, end_s: 16, quote: "q" })).toEqual({ startAt: 9.5, loop: { start: 9.5, end: 19 } });
    expect(evidenceWindow({ start_s: 1.5, end_s: 4, quote: "q" })).toEqual({ startAt: 0, loop: { start: 0, end: 7 } });
  });
});
