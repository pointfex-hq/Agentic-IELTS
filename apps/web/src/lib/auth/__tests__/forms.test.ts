import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import createClient from "openapi-fetch";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";

import type { paths } from "@/lib/api/schema";

import { refreshSession, registerAndSignIn, safeNextPath, signIn } from "../forms";

const base = "http://localhost/api/proxy";
const auth = `${base}/api/v1/auth`;
const server = setupServer();
beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

// Resolve fetch per request so MSW's interception applies.
const client = createClient<paths>({ baseUrl: base, fetch: (request) => globalThis.fetch(request) });
const credentials = { email: "learner@example.com", password: "correct horse" };

function error(status: number, code: string) {
  return () => HttpResponse.json({ error: { code, message: code } }, { status });
}

describe("sign in", () => {
  it("posts the credentials to the proxy login", async () => {
    let body: unknown;
    server.use(http.post(`${auth}/login`, async ({ request }) => {
      body = await request.json();
      return HttpResponse.json({});
    }));
    expect(await signIn(client, credentials)).toEqual({ ok: true });
    expect(body).toEqual(credentials);
  });

  it.each([
    [401, "not_authenticated", "The email or password is not correct."],
    [429, "rate_limited", "Too many attempts. Wait a minute and try again."],
    [500, "not_implemented", "We could not sign you in. Please try again."],
  ])("explains a %i response", async (status, code, message) => {
    server.use(http.post(`${auth}/login`, error(status, code)));
    expect(await signIn(client, credentials)).toEqual({ ok: false, message });
  });

  it("explains a network failure", async () => {
    server.use(http.post(`${auth}/login`, () => HttpResponse.error()));
    expect(await signIn(client, credentials)).toEqual({ ok: false, message: "We could not reach the server. Check your connection and try again." });
  });
});

describe("register", () => {
  it("creates the account and then signs in", async () => {
    const calls: string[] = [];
    server.use(
      http.post(`${auth}/register`, async ({ request }) => {
        calls.push("register");
        expect(await request.json()).toEqual({ ...credentials, display_name: "Rahim" });
        return HttpResponse.json({ id: "8dd0fe6d-319d-4e15-8d63-c9cc5ccf9d2c", email: credentials.email, display_name: "Rahim", role: "learner" });
      }),
      http.post(`${auth}/login`, () => {
        calls.push("login");
        return HttpResponse.json({});
      }),
    );
    expect(await registerAndSignIn(client, { ...credentials, display_name: "Rahim" })).toEqual({ ok: true });
    expect(calls).toEqual(["register", "login"]);
  });

  it("does not sign in when the email is taken", async () => {
    let signedIn = false;
    server.use(
      http.post(`${auth}/register`, error(409, "invalid_request")),
      http.post(`${auth}/login`, () => {
        signedIn = true;
        return HttpResponse.json({});
      }),
    );
    expect(await registerAndSignIn(client, { ...credentials, display_name: "Rahim" })).toEqual({ ok: false, message: "An account with this email already exists. Sign in instead." });
    expect(signedIn).toBe(false);
  });

  it("asks for the missing fields on 422", async () => {
    server.use(http.post(`${auth}/register`, error(422, "invalid_request")));
    expect(await registerAndSignIn(client, { ...credentials, display_name: "" })).toEqual({ ok: false, message: "Enter your name, email and password." });
  });
});

describe("session refresh", () => {
  it("renews the session from the refresh cookie", async () => {
    server.use(http.post(`${auth}/refresh`, () => HttpResponse.json({})));
    expect(await refreshSession(client)).toBe(true);
  });

  it("reports no session when the refresh cookie is missing or the server is unreachable", async () => {
    server.use(http.post(`${auth}/refresh`, error(401, "not_authenticated")));
    expect(await refreshSession(client)).toBe(false);
    server.use(http.post(`${auth}/refresh`, () => HttpResponse.error()));
    expect(await refreshSession(client)).toBe(false);
  });
});

describe("safeNextPath", () => {
  it("keeps same-site paths", () => {
    expect(safeNextPath("/attempts/42?x=1")).toBe("/attempts/42?x=1");
    expect(safeNextPath("/progress")).toBe("/progress");
  });

  it("falls back for missing, off-site and auth-page targets", () => {
    for (const next of [null, undefined, "", "tests", "//evil.example", "https://evil.example", "/\\evil.example", "/login", "/register?next=/tests"]) {
      expect(safeNextPath(next)).toBe("/tests");
    }
  });
});
