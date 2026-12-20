import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import createClient from "openapi-fetch";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it } from "vitest";

import type { paths } from "@/lib/api/schema";
import { saveAnswers } from "@/lib/session/session-api";

import { browserUrl, fetchWithSession } from "../client";

describe("browserUrl", () => {
  it("sends API-relative URLs such as local signed audio through the proxy", () => {
    expect(browserUrl("/api/v1/audio/files/tests/a.mp3?expires=1&sig=abc")).toBe("/api/proxy/api/v1/audio/files/tests/a.mp3?expires=1&sig=abc");
  });

  it("leaves absolute and already proxied URLs unchanged", () => {
    expect(browserUrl("https://bucket.s3.example/a.mp3?X-Amz-Signature=1")).toBe("https://bucket.s3.example/a.mp3?X-Amz-Signature=1");
    expect(browserUrl("/api/proxy/api/v1/audio/files/a.mp3")).toBe("/api/proxy/api/v1/audio/files/a.mp3");
  });
});

describe("fetchWithSession", () => {
  const base = "http://localhost/api/proxy";
  const attempt = "98a03d6a-c14e-4c1a-8622-7ead56a73356";
  const batch = [{ question_id: "dcf2271f-308d-5eed-8f4c-738f55a8f3c4", response: { text: "Tuesday" } }];
  const client = createClient<paths>({ baseUrl: base, fetch: fetchWithSession });
  const server = setupServer();
  const unauthenticated = () => HttpResponse.json({ error: { code: "not_authenticated", message: "Sign in to continue." } }, { status: 401 });
  let signedIn: boolean;
  let renewals: number;
  let stored: unknown[];

  /** The proxy with an expired access cookie; `renew` answers the refresh call. */
  function expiredSession(renew: () => Response) {
    server.use(
      http.put(`${base}/api/v1/attempts/:id/answers`, async ({ request }) => {
        if (!signedIn) return unauthenticated();
        stored.push(await request.json());
        return HttpResponse.json({ saved: 1 });
      }),
      http.post(`${base}/api/v1/auth/refresh`, () => {
        renewals += 1;
        return renew();
      }),
    );
  }
  function renewed() {
    signedIn = true;
    return HttpResponse.json({});
  }

  beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
  beforeEach(() => { signedIn = false; renewals = 0; stored = []; });
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());

  it("renews an expired session and saves the same answers", async () => {
    expiredSession(renewed);
    expect(await saveAnswers(client, attempt, batch)).toEqual({ kind: "saved" });
    expect(stored).toEqual([{ answers: batch }]);
    expect(renewals).toBe(1);
  });

  it("shares one renewal between requests that expire together, and renews again later", async () => {
    expiredSession(renewed);
    await Promise.all([saveAnswers(client, attempt, batch), saveAnswers(client, attempt, batch)]);
    expect(stored).toHaveLength(2);
    expect(renewals).toBe(1);
    signedIn = false;
    expect(await saveAnswers(client, attempt, batch)).toEqual({ kind: "saved" });
    expect(renewals).toBe(2);
  });

  it("reports signed out when the refresh cookie is no longer valid", async () => {
    expiredSession(unauthenticated);
    expect(await saveAnswers(client, attempt, batch)).toEqual({ kind: "stopped", code: "not_authenticated" });
    expect(renewals).toBe(1);
  });

  it.each([
    ["a server error", () => HttpResponse.json({}, { status: 503 })],
    ["a lost connection", () => HttpResponse.error()],
  ])("keeps the answers for a later retry when the renewal hits %s", async (_, renew) => {
    expiredSession(renew);
    expect(await saveAnswers(client, attempt, batch)).toEqual({ kind: "offline" });
  });

  it("does not renew when the sign-in itself is refused", async () => {
    expiredSession(renewed);
    server.use(http.post(`${base}/api/v1/auth/login`, unauthenticated));
    const { response } = await client.POST("/api/v1/auth/login", { body: { email: "learner@example.com", password: "wrong" } });
    expect(response.status).toBe(401);
    expect(renewals).toBe(0);
  });
});
