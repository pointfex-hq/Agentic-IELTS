import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { POST } from "./route";

const context = (path: string[]) => ({ params: Promise.resolve({ path }) }) as RouteContext<"/api/proxy/[...path]">;

afterEach(() => vi.unstubAllGlobals());

describe("API proxy", () => {
  it("adds the access cookie as an authorization header", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify([])));
    vi.stubGlobal("fetch", fetchMock);
    await POST(new NextRequest("http://web.test/api/proxy/api/v1/tests", { method: "POST", headers: { cookie: "agentic_ielts_access=token" } }), context(["api", "v1", "tests"]));
    expect(new Headers(fetchMock.mock.calls[0][1].headers).get("authorization")).toBe("Bearer token");
  });

  it("hides login tokens and sets scoped httpOnly cookies", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ access_token: "secret" }), {
      headers: { "set-cookie": "refresh_token=refresh; HttpOnly; Max-Age=604800; Path=/api/v1/auth/refresh; SameSite=lax" },
    })));
    const response = await POST(new NextRequest("http://web.test/api/proxy/api/v1/auth/login", { method: "POST" }), context(["api", "v1", "auth", "login"]));
    const setCookie = response.headers.get("set-cookie") ?? "";
    expect(await response.json()).toEqual({});
    expect(setCookie).toContain("agentic_ielts_access=secret");
    expect(setCookie).toContain("refresh_token=refresh");
    expect(setCookie).toContain("Path=/api/proxy/api/v1/auth/refresh");
    expect(setCookie).not.toContain("Path=/api/v1/");
    expect(response.cookies.get("refresh_token")?.path).toBe("/api/proxy/api/v1/auth/refresh");
    expect(response.cookies.get("refresh_token")?.httpOnly).toBe(true);
  });

  it("rejects encoded slash and backslash paths without fetching", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    for (const unsafePath of [["api", "v1", "//evil.example"], ["api", "v1", "\\evil.example"]]) {
      const response = await POST(new NextRequest("http://web.test/api/proxy/api/v1/tests", { method: "POST" }), context(unsafePath));
      expect(response.status).toBe(400);
    }
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("forwards only the refresh cookie to the refresh endpoint", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ access_token: "renewed" })));
    vi.stubGlobal("fetch", fetchMock);
    await POST(new NextRequest("http://web.test/api/proxy/api/v1/auth/refresh", { method: "POST", headers: { cookie: "refresh_token=refresh; agentic_ielts_access=old" } }), context(["api", "v1", "auth", "refresh"]));
    expect(new Headers(fetchMock.mock.calls[0][1].headers).get("cookie")).toBe("refresh_token=refresh");
  });
});
