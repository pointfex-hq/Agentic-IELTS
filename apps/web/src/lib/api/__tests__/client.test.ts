import { describe, expect, it } from "vitest";

import { browserUrl } from "../client";

describe("browserUrl", () => {
  it("sends API-relative URLs such as local signed audio through the proxy", () => {
    expect(browserUrl("/api/v1/audio/files/tests/a.mp3?expires=1&sig=abc")).toBe("/api/proxy/api/v1/audio/files/tests/a.mp3?expires=1&sig=abc");
  });

  it("leaves absolute and already proxied URLs unchanged", () => {
    expect(browserUrl("https://bucket.s3.example/a.mp3?X-Amz-Signature=1")).toBe("https://bucket.s3.example/a.mp3?X-Amz-Signature=1");
    expect(browserUrl("/api/proxy/api/v1/audio/files/a.mp3")).toBe("/api/proxy/api/v1/audio/files/a.mp3");
  });
});
