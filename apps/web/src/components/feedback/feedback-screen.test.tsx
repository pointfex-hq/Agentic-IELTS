// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { delay, http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import { afterAll, afterEach, beforeAll, beforeEach, expect, it, vi } from "vitest";

import { AudioPlayer } from "@/components/player";
import type { components } from "@/lib/api/schema";

import { FeedbackScreen } from "./feedback-screen";

vi.mock("@/lib/api/client", async () => {
  const { default: createClient } = await import("openapi-fetch");
  return {
    apiClient: createClient({
      baseUrl: "http://localhost/api/proxy",
      fetch: (request) => globalThis.fetch(request),
    }),
  };
});

// The real player needs media elements; the tests only check the window it is given.
vi.mock("@/components/player", () => ({ AudioPlayer: vi.fn(() => null) }));

type Feedback = components["schemas"]["Feedback"];
type Explanation = components["schemas"]["Explanation"];
type ReadingExplanation = components["schemas"]["ReadingExplanation"];

const attemptId = "a02bc5fa-dabc-44b9-b87c-959ae34bad70";
const api = `http://localhost/api/proxy/api/v1/attempts/${attemptId}`;
const wrongId = "a02bc5fa-dabc-44b9-b87c-000000000011";
const blankId = "a02bc5fa-dabc-44b9-b87c-000000000012";
const rightId = "a02bc5fa-dabc-44b9-b87c-000000000013";

const question = (id: string, number: number, label: string) => ({
  id,
  number,
  prompt: { label },
  type: "sentence_completion" as const,
});

const attempt: components["schemas"]["AttemptState"] = {
  id: attemptId,
  test_id: "a02bc5fa-dabc-44b9-b87c-0000000000ff",
  module: "listening",
  mode: "practice",
  status: "submitted",
  current_section: null,
  server_now: "2026-12-01T10:00:00Z",
  answers: [],
  sections: [
    {
      section_no: 2,
      instructions: "Answer questions 11-13.",
      started_at: null,
      deadline_at: null,
      groups: [
        {
          id: "a02bc5fa-dabc-44b9-b87c-0000000000a1",
          type: "sentence_completion",
          instructions: "Write ONE WORD AND/OR A NUMBER.",
          word_limit: { max_words: 1, allow_number: true },
          options: null,
          n_correct: null,
          allow_reuse: false,
          image_key: null,
          template: null,
          questions: [
            question(wrongId, 11, "Day of the tour"),
            question(blankId, 12, "Where to park"),
            question(rightId, 13, "Start time"),
          ],
        },
      ],
    },
  ],
};

const result: components["schemas"]["Result"] = {
  module: "listening",
  raw_score: 1,
  accuracy_percent: 33.3,
  band_estimate: null,
  label: "Partial attempt: raw score only",
  section_scores: [{ section_no: 2, raw_score: 1 }],
  type_accuracy: [{ question_type: "sentence_completion", attempted: 3, correct: 1 }],
  questions: [
    {
      question_id: wrongId,
      is_correct: false,
      reason_code: "wrong",
      correct_answer: "Tuesday",
      response: { text: "Thursday" },
      matched_answer: null,
      // The quote passed a fuzzy check: it differs from the line in case and punctuation.
      evidence: { start_s: 12.5, end_s: 16, quote: "its on tuesday the 13th" },
    },
    {
      question_id: blankId,
      is_correct: false,
      reason_code: "blank",
      correct_answer: "hall",
      response: null,
      matched_answer: null,
      // Not in the line at all: the whole line is highlighted instead.
      evidence: { start_s: 1.5, end_s: 4, quote: "park behind the community hall" },
    },
    {
      question_id: rightId,
      is_correct: true,
      reason_code: "correct",
      correct_answer: "10",
      response: { text: "10" },
      matched_answer: "10",
      evidence: { start_s: 12, end_s: 17, quote: "at ten" },
    },
  ],
};

const transcript: components["schemas"]["SectionTranscript"] = {
  section_no: 2,
  segments: [
    { start_s: 0, end_s: 10, speaker: "Guide", text: "Welcome! Park behind the hall, please." },
    { start_s: 10, end_s: 12, speaker: "Guide", text: "Tuesday is our busiest day." },
    { start_s: 12, end_s: 17, speaker: "Guide", text: "The tour? It's on Tuesday, the 13th, at ten." },
    { start_s: 17, end_s: 20, speaker: "Guide", text: "Tickets for the 13th sell out fast." },
  ],
};

const explanation: Explanation = {
  error_tag: "distractor_trap",
  why_wrong: "You wrote Thursday, but the guide says the tour is on Tuesday.",
  where_in_audio: "At 00:12 the guide gives the day.",
  tip: "Listen for the day that is confirmed, not the first one mentioned.",
};
// The API's fixed fallback template (explainer.py) arrives as a normal ready explanation.
const fallback: Explanation = {
  error_tag: "blank",
  why_wrong: "You left this question blank, so it scores 0. The correct answer is \"hall\".",
  where_in_audio: "The answer is at 00:01-00:04 in the recording, where you hear: \"park behind the community hall\"",
  tip: "Always write an answer: a guess can score, a blank never does.",
};
const banglaExplanation: Explanation = { ...explanation, why_wrong: "আপনি বৃহস্পতিবার লিখেছেন, কিন্তু সফর মঙ্গলবার।" };

const readingExplanation: ReadingExplanation = {
  error_tag: "tfng_confusion",
  why_wrong: "You chose True, but the passage never compares the two fares.",
  where_in_passage: "Paragraph B only describes what farmers paid.",
  tip: "Choose Not Given when the passage does not answer the statement.",
};

const ready = (wrong: Explanation | ReadingExplanation): Feedback => ({
  status: "ready",
  items: [
    { question_id: wrongId, explanation: wrong },
    { question_id: blankId, explanation: fallback },
  ],
});

const server = setupServer();
const scrollIntoView = vi.fn();
let feedbackLangs: (string | null)[] = [];

beforeAll(() => {
  server.listen({ onUnhandledFrame: "error" });
  HTMLElement.prototype.scrollIntoView = scrollIntoView;
});
beforeEach(() => {
  feedbackLangs = [];
  server.use(
    http.get(api, () => HttpResponse.json(attempt)),
    http.get(`${api}/result`, () => HttpResponse.json(result)),
    http.get(`${api}/sections/2/transcript`, () => HttpResponse.json(transcript)),
  );
});
afterEach(() => {
  cleanup();
  server.resetHandlers();
  vi.clearAllMocks();
  vi.useRealTimers();
});
afterAll(() => server.close());

function useFeedback(respond: (lang: string | null) => Feedback | Promise<Feedback>) {
  server.use(
    http.get(`${api}/feedback`, async ({ request }) => {
      const lang = new URL(request.url).searchParams.get("lang");
      feedbackLangs.push(lang);
      return HttpResponse.json(await respond(lang));
    }),
  );
}

function renderScreen() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <FeedbackScreen attemptId={attemptId} />
    </QueryClientProvider>,
  );
}

function card(prompt: string) {
  const heading = screen.getByRole("heading", { name: prompt });
  const article = heading.closest("article");
  if (!article) throw new Error(`no card for ${prompt}`);
  return within(article);
}

async function listenTo(prompt: string) {
  fireEvent.click(card(prompt).getByRole("button", { name: "Listen to the evidence" }));
  return screen.findByText((_, element) => element?.getAttribute("aria-current") === "true");
}

function playerProps() {
  return vi.mocked(AudioPlayer).mock.lastCall?.[0];
}

it("polls pending feedback and replaces the placeholder when it is ready", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let calls = 0;
  useFeedback(() =>
    calls++ === 0
      ? { status: "pending", items: [{ question_id: wrongId, explanation: null }, { question_id: blankId, explanation: null }] }
      : ready(explanation),
  );
  renderScreen();

  expect(await screen.findByText("Preparing your explanations…")).toBeTruthy();
  expect(card("Day of the tour").getByText("Explanation is being prepared.")).toBeTruthy();

  await vi.advanceTimersByTimeAsync(2_600);

  expect(await screen.findByText(explanation.why_wrong)).toBeTruthy();
  expect(screen.queryByText("Preparing your explanations…")).toBeNull();
  expect(screen.queryByText("Explanation is being prepared.")).toBeNull();
  expect(screen.queryByRole("heading", { name: "Start time" })).toBeNull(); // correct answers have no card
});

it("shows the fallback template like any other explanation, with its tip", async () => {
  useFeedback(() => ready(explanation));
  renderScreen();

  const blank = await waitFor(() => card("Where to park"));
  expect(blank.getByText(fallback.why_wrong)).toBeTruthy();
  expect(blank.getByText(fallback.where_in_audio)).toBeTruthy();
  expect(blank.getByText(fallback.tip)).toBeTruthy();
  expect(blank.getByText("blank")).toBeTruthy();
  expect(blank.getByText("No answer")).toBeTruthy();
  expect(card("Day of the tour").getByText(explanation.tip)).toBeTruthy();
});

it("shows where the answer is in the passage for a Reading explanation", async () => {
  useFeedback(() => ready(readingExplanation));
  renderScreen();

  const reading = await waitFor(() => card("Day of the tour"));
  expect(reading.getByText(readingExplanation.where_in_passage)).toBeTruthy();
  expect(reading.getByText(readingExplanation.why_wrong)).toBeTruthy();
  expect(reading.getByText("tfng confusion")).toBeTruthy();
  expect(card("Where to park").getByText(fallback.where_in_audio)).toBeTruthy(); // Listening shape unchanged
});

it("jumps to the evidence line chosen by time and marks the quote despite case and punctuation", async () => {
  useFeedback(() => ready(explanation));
  renderScreen();
  await screen.findByText(explanation.why_wrong);

  const line = await listenTo("Day of the tour");

  expect(line.textContent).toBe("Guide: The tour? It's on Tuesday, the 13th, at ten.");
  expect(line.querySelector("mark")?.textContent).toBe("It's on Tuesday, the 13th");
  // "Tuesday" and "13th" are in other lines too; only the evidence line is highlighted.
  expect(document.querySelectorAll('[aria-current="true"]')).toHaveLength(1);
  expect(scrollIntoView.mock.contexts.at(-1)).toBe(line);
  expect(playerProps()).toMatchObject({ mode: "practice", startAt: 9.5, loop: { start: 9.5, end: 19 } });
});

it("highlights the whole evidence line when the quote is not in it, and clamps the window at 0", async () => {
  useFeedback(() => ready(explanation));
  renderScreen();
  await screen.findByText(explanation.why_wrong);

  const line = await listenTo("Where to park");

  expect(line.textContent).toBe("Guide: Welcome! Park behind the hall, please.");
  expect(line.querySelector("mark")).toBeNull();
  expect(playerProps()).toMatchObject({ startAt: 0, loop: { start: 0, end: 7 } });
});

it("requests Bangla feedback and keeps the transcript on screen while it loads", async () => {
  let releaseBangla: () => void = () => undefined;
  const banglaArrived = new Promise<void>((resolve) => {
    releaseBangla = resolve;
  });
  useFeedback(async (lang) => {
    if (lang === "bn") {
      await banglaArrived;
      await delay(10);
      return ready(banglaExplanation);
    }
    return ready(explanation);
  });
  renderScreen();
  await screen.findByText(explanation.why_wrong);
  await listenTo("Day of the tour");

  fireEvent.click(screen.getByRole("button", { name: "বাংলা" }));

  await waitFor(() => expect(feedbackLangs).toContain("bn"));
  expect(screen.getByRole("button", { name: "বাংলা" }).getAttribute("aria-pressed")).toBe("true");
  expect(document.querySelector('[aria-current="true"]')?.textContent).toContain("It's on Tuesday");
  expect(screen.getByText(explanation.why_wrong)).toBeTruthy(); // previous language until bn arrives

  releaseBangla();
  expect(await screen.findByText(banglaExplanation.why_wrong)).toBeTruthy();
  expect(feedbackLangs).toEqual(["en", "bn"]);
});
