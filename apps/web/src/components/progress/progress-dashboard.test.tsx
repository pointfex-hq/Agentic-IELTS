import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import { renderToStaticMarkup } from "react-dom/server";
import { afterAll, afterEach, beforeAll, expect, it, vi } from "vitest";

import type { components } from "@/lib/api/schema";
import { progressFixture } from "@/mocks/fixtures";

import { ProgressDashboard } from "./progress-dashboard";
import { progressQuery, recommendationsQuery } from "./progress-query";

vi.mock("@/lib/api/client", async () => {
  const { default: createClient } = await import("openapi-fetch");
  return {
    apiClient: createClient({
      baseUrl: "http://localhost/api/proxy",
      fetch: (request) => globalThis.fetch(request),
    }),
  };
});

const api = "http://localhost/api/proxy/api/v1/me";
const progressUrl = api + "/progress";
const recommendationsUrl = api + "/recommendations";
const earlierDate = "2026-12-01T09:30:00Z";
const laterDate = "2026-12-09T20:15:00Z";

const recordedProgress = {
  type_accuracy: [{ question_type: "form_completion", correct: 18, attempted: 24 }],
  recent_type_accuracy: [{ question_type: "form_completion", correct: 5, attempted: 10 }],
  error_tags: { spelling: 6, blank: 2 },
  history: [
    { id: "f43d2a32-2d47-459a-b0f2-9649337e1c83", mode: "exam", raw_score: 30, band_estimate: 7, submitted_at: laterDate },
    { id: "49925f4f-19f8-41cd-a1c1-158b606db857", mode: "practice", raw_score: 8, band_estimate: null, submitted_at: earlierDate },
  ],
  weakest_types: ["form_completion"],
} satisfies components["schemas"]["ProgressSummary"];

const nextPractice = [{
  test_id: "2b6c1f0e-7d4a-4e1b-8c3d-5a6b7c8d9e0f",
  section_no: 1,
  question_type: "form_completion",
  question_types: ["form_completion", "mcq_single"],
  reason: "weakest_type",
  tip: "Check how many words you may use before you listen.",
}] satisfies components["schemas"]["Recommendation"][];

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

function renderDashboard(client = new QueryClient()) {
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <ProgressDashboard />
    </QueryClientProvider>,
  );
}

async function dashboardFixture(progress: () => Response, recommendations?: () => Response) {
  server.use(http.get(progressUrl, progress));
  const client = new QueryClient();
  await client.prefetchQuery({ ...progressQuery, gcTime: Infinity });
  if (recommendations) {
    server.use(http.get(recommendationsUrl, recommendations));
    await client.prefetchQuery({ ...recommendationsQuery, gcTime: Infinity });
  }
  return renderDashboard(client);
}

it("announces the initial loading state", () => {
  expect(renderDashboard()).toContain('role="status"');
  expect(renderDashboard()).toContain("Loading your progress");
});

it("offers a practice link to a new learner", async () => {
  const html = await dashboardFixture(() => HttpResponse.json(progressFixture), () => HttpResponse.json([]));
  expect(html).toContain("Start your first practice section");
  expect(html).toContain('href="/tests"');
  expect(html).not.toContain("Attempts over time");
  expect(html).not.toContain("Recommended practice");
});

it("shows server accuracy and errors, raw scores in time order, and accessible data tables", async () => {
  const html = await dashboardFixture(() => HttpResponse.json(recordedProgress), () => HttpResponse.json(nextPractice));
  expect(html).toContain("Accuracy by question type");
  expect(html).toContain("75%");
  expect(html).not.toContain(">50%<");
  expect(html).toContain("Top error tags");
  expect(html).toContain("Spelling");
  expect(html).toContain(">6<");
  expect(html).toContain("Attempts over time");
  expect(html).toContain("Latest estimated band");
  expect(html).toContain(">7.0<");
  expect(html).toContain(">8<");
  expect(html).toContain(">30<");
  expect(html.indexOf(earlierDate)).toBeLessThan(html.indexOf(laterDate));
  expect(html.match(/role="img"/g)).toHaveLength(3);
  expect(html.match(/<summary\b/g)).toHaveLength(3);
  expect(html).toContain("View attempt history data table");
  expect(html).toContain("Full tests are out of 40. Practice attempts are out of 10 per section.");
  expect(html).toContain("A lower raw score can reflect fewer questions.");
  expect(html).toMatch(/<p id="progress-raw-score-scale">/);
  expect(html).toMatch(/<canvas\b[^>]*aria-describedby="progress-raw-score-scale"/);
  expect(html).toMatch(/<table\b[^>]*aria-describedby="progress-raw-score-scale"/);
  expect(html).toContain("View accuracy data table");
  expect(html).toContain("View error tags data table");
  expect(html).toContain("Recommended practice");
  expect(html).toContain(nextPractice[0].tip);
  expect(html).toContain('href="/tests"');
});

it("uses recent server accuracy when all-time statistics are pending, and shows no band for partial practice", async () => {
  const html = await dashboardFixture(() => HttpResponse.json({
    ...recordedProgress,
    type_accuracy: [],
    error_tags: {},
    history: recordedProgress.history.filter(({ band_estimate }) => band_estimate === null),
  }));
  expect(html).toContain("Last five attempts");
  expect(html).toContain("50%");
  expect(html).not.toContain(">Band estimate<");
  expect(html).not.toContain("Latest estimated band");
  expect(html).toContain("No error tags have been recorded yet");
});

it("announces a retryable progress error", async () => {
  const html = await dashboardFixture(() => HttpResponse.json({ error: { code: "internal_error" } }, { status: 500 }));
  expect(html).toContain('role="alert"');
  expect(html).toContain("Try again");
  expect(html).not.toContain("Start your first practice section");
});

it.each([404, 501])("hides recommendations when the API returns %i", async (status) => {
  const html = await dashboardFixture(
    () => HttpResponse.json(recordedProgress),
    () => HttpResponse.json({ error: { code: "unavailable" } }, { status }),
  );
  expect(html).toContain("Attempts over time");
  expect(html).not.toContain("Recommended practice");
  expect(html).not.toContain('role="alert"');
});

it("keeps progress visible when recommendations fail", async () => {
  const html = await dashboardFixture(
    () => HttpResponse.json(recordedProgress),
    () => HttpResponse.json({ error: { code: "internal_error" } }, { status: 500 }),
  );
  expect(html).toContain("Accuracy by question type");
  expect(html).toContain("Try recommendations again");
});
