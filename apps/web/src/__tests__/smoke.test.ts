import { describe, expect, it } from "vitest";

import nextConfig from "../../next.config";

describe("web smoke", () => {
  it("loads the Next.js config", () => {
    expect(typeof nextConfig).toBe("object");
  });
});
