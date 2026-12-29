// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import { afterAll, afterEach, beforeAll, beforeEach, expect, it, vi } from "vitest";

import type { components } from "@/lib/api/schema";
import { academicReadingFixture } from "@/mocks/reading-fixture";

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

type Schemas = components["schemas"];
type Explanation = Schemas["ReadingExplanation"];

const attemptId = academicReadingFixture.id;
const api = `http://localhost/api/proxy/api/v1/attempts/${attemptId}`;
const [first, second] = academicReadingFixture.sections;
const headings = first.groups[0].questions;
const statements = first.groups[1].questions;
const sentences = first.groups[2].questions;
const mcq = second.groups[0].questions[0];
const wrong = statements[1]; // number 5, correct answer FALSE
const notGiven = statements[2]; // number 6
const blank = sentences[0]; // number 10
const right = headings[0]; // number 1

const unsafe = '<img src="x" onerror="alert(1)">';
const [paragraphA, paragraphB, paragraphC] = first.passage.texts[0].paragraphs;
// Characters outside the BMP before the span: the API counts each as one, JavaScript as two.
const textB = `🌿🌿 ${unsafe} ${paragraphB.text}`;
const attempt: Schemas["AttemptState"] = {
  ...academicReadingFixture,
  status: "submitted",
  sections: academicReadingFixture.sections.map((section) => section.section_no !== 1 ? section : {
    ...section,
    passage: { ...first.passage, texts: [{ heading: null, paragraphs: [paragraphA, { label: "B", text: textB }, paragraphC] }] },
  }),
};

/** Evidence with the offsets Python would store: code points. */
function evidence(paragraph: string, text: string, quote: string, role: Schemas["TextEvidence"]["role"]): Schemas["TextEvidence"] {
  const start_char = Array.from(text.slice(0, text.indexOf(quote))).length;
  return { paragraph, start_char, end_char: start_char + Array.from(quote).length, quote, role };
}

const row = (question_id: string, more: Partial<Schemas["QuestionResult"]>): Schemas["QuestionResult"] => ({
  question_id,
  is_correct: false,
  reason_code: "wrong",
  correct_answer: "FALSE",
  matched_answer: null,
  response: { choice: "TRUE" },
  evidence: evidence("A", paragraphA.text, "along the outer edge", "contradicts"),
  ...more,
});

const result: Schemas["Result"] = {
  module: "reading",
  exam_type: "academic",
  raw_score: 1,
  accuracy_percent: 20,
  band_estimate: null,
  label: "Partial attempt: raw score only",
  section_scores: [{ section_no: 1, raw_score: 1 }],
  type_accuracy: [],
  questions: [
    row(right.id, {
      is_correct: true, reason_code: "correct", correct_answer: "i", response: { choice: "i" },
      evidence: evidence("A", paragraphA.text, paragraphA.text.slice(0, 20), "supports"),
    }),
    row(wrong.id, {}),
    row(notGiven.id, {
      correct_answer: "NOT_GIVEN",
      evidence: evidence("B", textB, "Half the trays sat above ceramic tiles", "anchor"),
    }),
    row(blank.id, {
      reason_code: "blank", correct_answer: "felt pads", response: null,
      evidence: { paragraph: "C", start_char: 9_000, end_char: 9_010, quote: "felt pads", role: "supports" },
    }),
    row(mcq.id, {
      correct_answer: "A", response: { choice: "B" },
      evidence: evidence("A", second.passage.texts[0].paragraphs[0].text, "The two air streams stay apart", "supports"),
    }),
  ],
};

const explanation = (why_wrong: string, error_tag: Explanation["error_tag"] = "distractor_trap"): Explanation => ({
  error_tag,
  why_wrong,
  where_in_passage: `Where: ${why_wrong}`,
  tip: `Tip for ${why_wrong}`,
});
const wrongIds = [wrong.id, notGiven.id, blank.id, mcq.id];
const ready: Schemas["Feedback"] = {
  status: "ready",
  items: [
    { question_id: wrong.id, explanation: explanation("The sensors were at the edge.") },
    { question_id: notGiven.id, explanation: explanation(`The origin is never named. ${unsafe}`, "tfng_confusion") },
    { question_id: blank.id, explanation: explanation("You left this blank.", "blank") },
    { question_id: mcq.id, explanation: explanation("Crumbs are kept out.") },
  ],
};
const pending: Schemas["Feedback"] = {
  status: "pending",
  items: wrongIds.map((question_id) => ({ question_id, explanation: null })),
};

const server = setupServer();
const scrollIntoView = vi.fn();
let langs: (string | null)[] = [];

beforeAll(() => {
  server.listen({ onUnhandledFrame: "error" });
  HTMLElement.prototype.scrollIntoView = scrollIntoView;
});
beforeEach(() => {
  langs = [];
  server.use(
    http.get(api, () => HttpResponse.json(attempt)),
    http.get(`${api}/result`, () => HttpResponse.json(result)),
  );
});
afterEach(() => {
  cleanup();
  server.resetHandlers();
  vi.clearAllMocks();
  vi.useRealTimers();
  window.location.hash = "";
});
afterAll(() => server.close());

function useFeedback(respond: (lang: string | null) => Schemas["Feedback"] | null) {
  server.use(http.get(`${api}/feedback`, ({ request }) => {
    const lang = new URL(request.url).searchParams.get("lang");
    langs.push(lang);
    const body = respond(lang);
    return body ? HttpResponse.json(body) : HttpResponse.json({ error: { code: "internal", message: "Down" } }, { status: 500 });
  }));
}

function renderScreen() {
  const client = new QueryClient();
  return render(<QueryClientProvider client={client}><FeedbackScreen attemptId={attemptId} /></QueryClientProvider>);
}

async function card(question: { id: string }) {
  await screen.findByRole("region", { name: "Answers" });
  const element = document.getElementById(`question-${question.id}`);
  if (!element) throw new Error(`no card for ${question.id}`);
  return within(element);
}

async function show(question: { id: string }) {
  fireEvent.click((await card(question)).getByRole("button", { name: /^Show/ }));
  await screen.findByRole("region", { name: "Passage" });
}

const highlighted = () => document.querySelectorAll<HTMLElement>('[aria-current="true"]');

it("describes a True/False swap without reclassifying other mistakes", async () => {
  useFeedback(() => ({
    ...ready,
    items: ready.items.map((item) => item.question_id === wrong.id || item.question_id === mcq.id
      ? { ...item, explanation: explanation("Compare the statement with the evidence.", "other") }
      : item),
  }));
  renderScreen();
  expect(await (await card(wrong)).findByText("True/False mix-up")).toBeTruthy();
  expect((await card(notGiven)).getByText("Not given confusion")).toBeTruthy();
  expect((await card(mcq)).getByText("Other")).toBeTruthy();
});

it("has a card for every question, with option names, and an explanation for the wrong ones", async () => {
  useFeedback(() => ready);
  renderScreen();
  expect(await screen.findByText("The sensors were at the edge.")).toBeTruthy();

  const wrongCard = await card(wrong);
  expect(wrongCard.getByRole("heading", { name: "Question 5: The sensors were fitted at the centre of each tray." })).toBeTruthy();
  expect(wrongCard.getByText("Your answer:").parentElement?.textContent).toBe("Your answer: True");
  expect(wrongCard.getByText("Correct answer:").parentElement?.textContent).toBe("Correct answer: False");
  expect(wrongCard.getByText("Distractor trap")).toBeTruthy();
  expect(wrongCard.getByText("Where: The sensors were at the edge.")).toBeTruthy();
  expect(wrongCard.getByText("Tip for The sensors were at the edge.")).toBeTruthy();

  expect((await card(blank)).getByText("Your answer:").parentElement?.textContent).toBe("Your answer: No answer");
  expect((await card(mcq)).getByText("Correct answer:").parentElement?.textContent)
    .toBe("Correct answer: A. To keep oven smells away from the packing area");

  const rightCard = await card(right);
  expect(rightCard.getByText("Correct")).toBeTruthy();
  expect(rightCard.queryByText(/could not prepare|being prepared|Tip/)).toBeNull();
  expect(rightCard.getByRole("button", { name: "Show in the passage" })).toBeTruthy();
});

it("polls while explanations are pending, then shows them and stops", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  useFeedback(() => (langs.length === 1 ? pending : ready));
  renderScreen();

  expect(await screen.findByText("Preparing your explanations…")).toBeTruthy();
  expect(screen.getAllByText("Explanation is being prepared.")).toHaveLength(wrongIds.length);

  await vi.advanceTimersByTimeAsync(2_600);
  expect(await screen.findByText("The sensors were at the edge.")).toBeTruthy();
  expect(screen.queryByText(/being prepared|Preparing/)).toBeNull();

  await vi.advanceTimersByTimeAsync(30_000);
  expect(langs).toHaveLength(2);
});

it("shows the fixed text for an answer that has no explanation when the feedback is ready", async () => {
  useFeedback(() => ({ ...ready, items: ready.items.map((item) => item.question_id === wrong.id ? { ...item, explanation: null } : item) }));
  renderScreen();
  await screen.findByText("You left this blank.");
  expect((await card(wrong)).getByText("We could not prepare an explanation for this answer.")).toBeTruthy();
});

it("keeps the cards when the explanations cannot be loaded, and tries again", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let down = true;
  useFeedback(() => (down ? null : ready));
  renderScreen();
  await screen.findByRole("region", { name: "Answers" });
  await vi.advanceTimersByTimeAsync(20_000); // three retries: 2.5 s, 5 s and 10 s
  expect((await screen.findByRole("alert")).textContent).toBe("We couldn’t load the explanations.");
  expect((await card(wrong)).getByText("False")).toBeTruthy();

  down = false;
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("The sensors were at the edge.")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});

it("highlights the evidence span in the right paragraph and moves there and back", async () => {
  useFeedback(() => ready);
  renderScreen();
  await show(wrong);

  expect(highlighted()).toHaveLength(1);
  expect(highlighted()[0].textContent).toBe(`A${paragraphA.text}`);
  const mark = highlighted()[0].querySelector("mark");
  expect(mark?.textContent).toBe("along the outer edge");
  expect(mark?.className).toContain("underline"); // not by colour alone
  expect(scrollIntoView.mock.contexts.at(-1)).toBe(mark);
  expect(document.activeElement).toBe(screen.getByRole("complementary", { name: "Evidence" }));

  scrollIntoView.mockClear();
  await show(wrong); // the same card again
  expect(scrollIntoView.mock.contexts).toEqual([mark]);

  fireEvent.click(screen.getByRole("button", { name: "Back to the answer" }));
  expect(document.activeElement).toBe((await card(wrong)).getByRole("button", { name: "Show in the passage" }));

  await show(mcq); // another passage
  expect(screen.getByRole("heading", { name: second.passage.title })).toBeTruthy();
  expect(document.querySelector("mark")?.textContent).toBe("The two air streams stay apart");
});

it("shows the anchor sentence of a NOT GIVEN answer, after emoji, and escapes all text", async () => {
  useFeedback(() => ready);
  renderScreen();
  await screen.findByText("The sensors were at the edge.");
  const notGivenCard = await card(notGiven);
  expect(notGivenCard.getByText("Nothing in the passage says this.")).toBeTruthy();
  expect(notGivenCard.getByText("Not given confusion")).toBeTruthy();
  expect(notGivenCard.getByText("Correct answer:").parentElement?.textContent).toBe("Correct answer: Not given");
  expect((await card(wrong)).queryByText("Nothing in the passage says this.")).toBeNull();

  await show(notGiven);
  expect(highlighted()[0].textContent).toBe(`B${textB}`);
  expect(document.querySelector("mark")?.textContent).toBe("Half the trays sat above ceramic tiles");
  expect(screen.getByText(/^Nothing in the passage says this\. The closest sentence/)).toBeTruthy();
  expect(document.querySelector("img")).toBeNull();
});

it("highlights the whole paragraph when the offsets are outside its text", async () => {
  useFeedback(() => ready);
  renderScreen();
  await show(blank);
  expect(highlighted()[0].textContent).toBe(`C${paragraphC.text}`);
  expect(document.querySelector("mark")?.textContent).toBe(paragraphC.text);
});

it("requests the other language and keeps the passage and the old cards while it loads", async () => {
  useFeedback((lang) => lang === "bn"
    ? { ...ready, items: [{ question_id: wrong.id, explanation: explanation("সেন্সরগুলো কিনারায় ছিল।") }, ...ready.items.slice(1)] }
    : ready);
  renderScreen();
  expect((await screen.findByText("The sensors were at the edge.")).parentElement?.lang).toBe("en");
  await show(wrong);

  fireEvent.click(screen.getByRole("button", { name: "বাংলা" }));
  expect(screen.getByText("The sensors were at the edge.")).toBeTruthy();
  expect((await screen.findByText("সেন্সরগুলো কিনারায় ছিল।")).parentElement?.lang).toBe("bn");
  expect(screen.getByText("You left this blank.").parentElement?.lang).toBe("en"); // the English fallback text
  expect(document.querySelector("mark")?.textContent).toBe("along the outer edge");
  expect(langs).toEqual(["en", "bn"]);
});

it.each([["wrong", wrong], ["correct", right]])("opens the %s card named in the address", async (_, question) => {
  window.location.hash = `#question-${question.id}`;
  useFeedback(() => ready);
  renderScreen();
  const button = (await card(question)).getByRole("button", { name: "Show in the passage" });

  await waitFor(() => expect(document.activeElement?.id).toBe(`question-${question.id}`));
  expect(button.getAttribute("aria-pressed")).toBe("true");
  expect(document.querySelector("mark")).toBeTruthy();
  expect(scrollIntoView.mock.contexts).toEqual([document.querySelector("mark"), document.activeElement]);

  await screen.findByText("The sensors were at the edge.");
  expect(scrollIntoView).toHaveBeenCalledTimes(2); // later data does not scroll again
});

it("ignores a hash that names no question", async () => {
  window.location.hash = "#question-unknown";
  useFeedback(() => ready);
  renderScreen();
  await screen.findByText("The sensors were at the edge.");
  expect(screen.getByText("Choose an answer to see its evidence in the passage.")).toBeTruthy();
  expect(scrollIntoView).not.toHaveBeenCalled();
});
