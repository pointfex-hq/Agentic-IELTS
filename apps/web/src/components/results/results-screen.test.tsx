import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import { redirect } from "next/navigation";
import { renderToStaticMarkup } from "react-dom/server";
import { afterAll, afterEach, beforeAll, expect, it, vi } from "vitest";

import type { components } from "@/lib/api/schema";

import { resultQueryOptions } from "./results-query";
import { ResultsScreen } from "./results-screen";

vi.mock("@/lib/api/client", async () => {
  const { default: createClient } = await import("openapi-fetch");
  return {
    apiClient: createClient({
      baseUrl: "http://localhost/api/proxy",
      fetch: (request) => globalThis.fetch(request),
    }),
  };
});

vi.mock("next/navigation", async (importOriginal) => ({
  ...await importOriginal<typeof import("next/navigation")>(),
  redirect: vi.fn(() => { throw new Error("test redirect"); }),
}));

type Result = components["schemas"]["Result"];
type QuestionResult = components["schemas"]["QuestionResult"];
type ReasonCode = components["schemas"]["ReasonCode"];

const attemptId = "a02bc5fa-dabc-44b9-b87c-959ae34bad70";
const attemptPath = "/attempts/" + attemptId;
const url = "http://localhost/api/proxy/api/v1" + attemptPath + "/result";
const sectionScores = [
  { section_no: 1, raw_score: 8 },
  { section_no: 2, raw_score: 7 },
  { section_no: 3, raw_score: 9 },
  { section_no: 4, raw_score: 6 },
];
const feedbackLabels = {
  correct: "Correct",
  blank: "No answer",
  wrong: "Incorrect",
  spelling_near_miss: "Check the spelling",
  plural_mismatch: "Check the singular or plural form",
  exceeds_word_limit: "Over the word limit",
  invalid_option: "Invalid option",
} satisfies Record<ReasonCode, string>;

function resultQuestions(sections: Result["section_scores"]): QuestionResult[] {
  const reasons: ReasonCode[] = [
    "blank", "wrong", "spelling_near_miss", "plural_mismatch", "exceeds_word_limit", "invalid_option",
  ];
  let missed = 0;
  return sections.flatMap(({ section_no, raw_score }) =>
    Array.from({ length: 10 }, (_, index) => {
      const is_correct = index < raw_score;
      const reason_code = is_correct ? "correct" : reasons[missed++ % reasons.length];
      return {
        question_id: "a02bc5fa-dabc-44b9-b87c-" + (section_no * 10 + index).toString().padStart(12, "0"),
        is_correct,
        reason_code,
        correct_answer: index === 1 ? ["A", "C"] : "Greenwood",
        response: reason_code === "blank" ? null
          : index === 1 ? { choice: "A" }
          : { text: is_correct ? "Greenwood" : "Other answer" },
        matched_answer: null,
        evidence: { start_s: 1, end_s: 2, quote: "Evidence belongs on the feedback screen." },
      };
    }),
  );
}

const fullResult: Result = {
  module: "listening",
  raw_score: 30,
  accuracy_percent: 75,
  band_estimate: 7,
  label: "Estimated",
  section_scores: sectionScores,
  type_accuracy: [
    { question_type: "matching", attempted: 16, correct: 10 },
    { question_type: "form_completion", attempted: 24, correct: 20 },
  ],
  questions: resultQuestions(sectionScores),
};

const partialSection = [{ section_no: 2, raw_score: 7 }];
const partialResult: Result = {
  module: "listening",
  raw_score: 7,
  accuracy_percent: 70,
  band_estimate: null,
  label: "Partial attempt: raw score only",
  section_scores: partialSection,
  type_accuracy: [{ question_type: "matching", attempted: 10, correct: 7 }],
  questions: resultQuestions(partialSection),
};

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
afterEach(() => {
  server.resetHandlers();
  vi.clearAllMocks();
});
afterAll(() => server.close());

function createQueryClient() {
  return new QueryClient({ defaultOptions: { queries: { gcTime: Infinity, staleTime: Infinity } } });
}

function renderResults(client: QueryClient) {
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <ResultsScreen attemptId={attemptId} />
    </QueryClientProvider>,
  );
}

async function loadFixture(handler: ReturnType<typeof http.get>) {
  server.use(handler);
  const client = createQueryClient();
  await client.prefetchQuery(resultQueryOptions(attemptId));
  return client;
}

it("shows the API band and score breakdown for a full attempt", async () => {
  const client = await loadFixture(http.get(url, () => HttpResponse.json(fullResult)));
  const markup = renderResults(client);
  expect(markup).toContain("Estimated band");
  expect(markup).toContain(">7.0<");
  expect(markup).toContain(">30<");
  expect(markup).toContain("/ 40");
  expect(markup).toContain("75%");
  expect(markup).toContain("Section 4");
  expect(markup).toContain("Accuracy by question type");
  expect(markup).toContain("62.5%");
  expect(markup).toContain("Question review");
  expect(markup).toContain("Greenwood");
  expect(markup).toContain("A, C");
  expect(markup).toContain("Unanswered");
  expect(markup).not.toContain("Evidence belongs");
  expect(markup).toContain('href="' + attemptPath + '/feedback"');
  expect(markup).toContain('href="/tests?question_type=matching"');
  for (const label of Object.values(feedbackLabels)) expect(markup).toContain(">" + label + "<");
});

it("uses the below-band label without a numeric estimate", async () => {
  const sections = sectionScores.map((section, index) => ({ ...section, raw_score: index === 0 ? 9 : 0 }));
  const result: Result = {
    ...fullResult,
    raw_score: 9,
    accuracy_percent: 22.5,
    band_estimate: null,
    label: "Below Band 4 (no estimate)",
    section_scores: sections,
    type_accuracy: [{ question_type: "matching", attempted: 40, correct: 9 }],
    questions: resultQuestions(sections),
  };
  const client = await loadFixture(http.get(url, () => HttpResponse.json(result)));
  const markup = renderResults(client);
  expect(markup).toContain("Below Band 4 (no estimate)");
  expect(markup).toContain("22.5%");
  expect(markup).not.toContain("Estimated band");
  expect(markup).toContain("Question review");
});

it("limits partial attempt results to the raw score, accuracy and API label", async () => {
  const client = await loadFixture(http.get(url, () => HttpResponse.json(partialResult)));
  const markup = renderResults(client);
  expect(markup).toContain(">7<");
  expect(markup).toContain("/ 10");
  expect(markup).toContain("70%");
  expect(markup).toContain("Partial attempt: raw score only");
  expect(markup).not.toContain("Estimated band");
  expect(markup).not.toContain("Section scores");
  expect(markup).not.toContain("Accuracy by question type");
  expect(markup).not.toContain("Question review");
});

it("redirects an unsubmitted attempt back to its session", async () => {
  const error = {
    error: { code: "attempt_not_submitted", message: "This attempt has not been submitted." },
  } satisfies components["schemas"]["ErrorEnvelope"];
  const client = await loadFixture(http.get(url, () => HttpResponse.json(error, { status: 409 })));
  expect(() => renderResults(client)).toThrow("test redirect");
  expect(redirect).toHaveBeenCalledWith(attemptPath);
});

it("shows a retry action when the request fails", async () => {
  const error = {
    error: { code: "forbidden", message: "You do not own this attempt." },
  } satisfies components["schemas"]["ErrorEnvelope"];
  const client = await loadFixture(http.get(url, () => HttpResponse.json(error, { status: 403 })));
  const markup = renderResults(client);
  expect(markup).toContain('role="alert"');
  expect(markup).toContain("Try again");
  expect(markup).not.toContain("You do not own this attempt");
  expect(redirect).not.toHaveBeenCalled();
});

it("announces when results are loading", () => {
  const markup = renderResults(createQueryClient());
  expect(markup).toContain('role="status"');
  expect(markup).toContain("Loading results");
});
