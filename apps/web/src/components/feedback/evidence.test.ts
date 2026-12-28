import { describe, expect, it } from "vitest";

import { codePointRange, evidenceLineIndex, evidenceWindow, quoteRange } from "./evidence";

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

describe("codePointRange", () => {
  const text = "Moss dries slowly.";
  const marked = (value: string, start: number, end: number) => {
    const range = codePointRange(value, start, end);
    return range && value.slice(...range);
  };

  it("marks a span at the start, in the middle and at the end", () => {
    expect(marked(text, 0, 4)).toBe("Moss");
    expect(marked(text, 5, 10)).toBe("dries");
    expect(marked(text, 11, 18)).toBe("slowly.");
    expect(marked(text, 0, 18)).toBe(text);
  });

  it("counts code points like the API, also after and inside characters outside the BMP", () => {
    const emoji = "The 🌿 moss 𝒙 dries.";
    expect(marked(emoji, 6, 10)).toBe("moss"); // Python: emoji[6:10]
    expect(marked(emoji, 4, 5)).toBe("🌿");
    expect(marked(emoji, 13, 19)).toBe("dries.");
  });

  it("cuts or drops offsets outside the text", () => {
    expect(marked(text, 11, 500)).toBe("slowly.");
    expect(codePointRange(text, 18, 20)).toBeNull();
    expect(codePointRange(text, 500, 600)).toBeNull();
    expect(codePointRange(text, -3, 4)).toBeNull();
    expect(codePointRange(text, 4, 4)).toBeNull();
    expect(codePointRange("", 0, 1)).toBeNull();
  });
});
