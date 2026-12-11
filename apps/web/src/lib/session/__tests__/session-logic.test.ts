import { describe, expect, it } from "vitest";

import { canNavigateToSection, formatDuration, secondsUntil } from "../session-logic";

describe("session logic", () => {
  it("locks earlier exam sections but leaves practice navigation open", () => {
    expect(canNavigateToSection("exam", 2, 1)).toBe(false);
    expect(canNavigateToSection("exam", 2, 3)).toBe(false);
    expect(canNavigateToSection("practice", 2, 1)).toBe(true);
  });

  it("uses the server deadline and never displays a negative time", () => {
    expect(secondsUntil("2026-12-12T00:01:01.000Z", Date.parse("2026-12-12T00:00:00.000Z"))).toBe(61);
    expect(secondsUntil("2026-12-11T23:59:59.000Z", Date.parse("2026-12-12T00:00:00.000Z"))).toBe(0);
    expect(formatDuration(61)).toBe("01:01");
  });
});
