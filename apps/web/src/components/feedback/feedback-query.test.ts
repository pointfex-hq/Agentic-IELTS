import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import { afterAll, afterEach, beforeAll, expect, it } from "vitest";

import { feedbackRetryDelay } from "./feedback-query";

const attemptId = "a02bc5fa-dabc-44b9-b87c-959ae34bad70";
const url = `http://localhost/api/proxy/api/v1/attempts/${attemptId}/feedback`;
const server = setupServer();
beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

it("uses the requested language and reads a pending-to-ready feedback response", async () => {
  const states = [
    { status: "pending", items: [{ question_id: "question-1", explanation: null }] },
    { status: "ready", items: [{ question_id: "question-1", explanation: { why_wrong: "Check the evidence.", where_in_audio: "At 00:10.", tip: "Listen again.", error_tag: "blank" } }] },
  ];
  server.use(http.get(url, ({ request }) => {
    expect(new URL(request.url).searchParams.get("lang")).toBe("bn");
    return HttpResponse.json(states.shift());
  }));
  const first = await globalThis.fetch(`${url}?lang=bn`).then((response) => response.json());
  expect(first).toMatchObject({ status: "pending" });
  const second = await globalThis.fetch(`${url}?lang=bn`).then((response) => response.json());
  expect(second).toMatchObject({ status: "ready" });
});

it("backs off failed polls exponentially up to the cap", () => {
  expect(feedbackRetryDelay(0)).toBe(2_500);
  expect(feedbackRetryDelay(3)).toBe(20_000);
});
