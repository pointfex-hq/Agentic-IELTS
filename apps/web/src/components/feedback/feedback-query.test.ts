import { QueryClient } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import { afterAll, afterEach, beforeAll, expect, it, vi } from "vitest";

import { feedbackPollDelay, feedbackQueryOptions, feedbackRetryDelay } from "./feedback-query";

vi.mock("@/lib/api/client", async () => {
  const { default: createClient } = await import("openapi-fetch");
  return {
    apiClient: createClient({
      baseUrl: "http://localhost/api/proxy",
      fetch: (request) => globalThis.fetch(request),
    }),
  };
});

const attemptId = "a02bc5fa-dabc-44b9-b87c-959ae34bad70";
const url = `http://localhost/api/proxy/api/v1/attempts/${attemptId}/feedback`;
const server = setupServer();
beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

it("requests feedback in the selected language through the query options", async () => {
  const langs: (string | null)[] = [];
  server.use(
    http.get(url, ({ request }) => {
      langs.push(new URL(request.url).searchParams.get("lang"));
      return HttpResponse.json({ status: "ready", items: [] });
    }),
  );
  const client = new QueryClient();

  await client.fetchQuery(feedbackQueryOptions(attemptId, "bn"));
  await client.fetchQuery(feedbackQueryOptions(attemptId, "en"));

  expect(langs).toEqual(["bn", "en"]);
});

it("polls only while explanations are pending", () => {
  expect(feedbackPollDelay({ status: "pending", items: [] }, 0)).toBe(2_500);
  expect(feedbackPollDelay({ status: "ready", items: [] }, 0)).toBe(false);
  expect(feedbackPollDelay(undefined, 0)).toBe(false);
});

it("backs off failed polls exponentially up to the cap", () => {
  expect(feedbackRetryDelay(0)).toBe(2_500);
  expect(feedbackRetryDelay(1)).toBe(5_000);
  expect(feedbackRetryDelay(3)).toBe(20_000);
  expect(feedbackRetryDelay(5)).toBe(20_000);
});
