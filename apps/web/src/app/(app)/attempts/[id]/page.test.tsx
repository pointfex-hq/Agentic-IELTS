// @vitest-environment jsdom
import { focusManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { academicReadingFixture } from "@/mocks/reading-fixture";
import AttemptPage from "./page";

const { GET, PUT, POST } = vi.hoisted(() => ({ GET: vi.fn(), PUT: vi.fn(), POST: vi.fn() }));
const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({ useParams: () => ({ id: "attempt" }), useRouter: () => router }));
vi.mock("@/lib/api/client", async (importOriginal) => ({ ...await importOriginal<typeof import("@/lib/api/client")>(), apiClient: { GET, PUT, POST } }));

const section = academicReadingFixture.sections[0];
const group = section.groups.find(({ type }) => type === "sentence_completion")!;
const question = group.questions[0];
const reading = { ...academicReadingFixture, mode: "exam", deadline_at: "2026-01-01T01:00:00Z", sections: [{ ...section, groups: [group] }] };
const listening = { ...reading, module: "listening", mode: "practice", deadline_at: null };
const input = () => document.getElementById(`answer-${question.id}`) as HTMLInputElement;
const settle = (ms = 0) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

let client: QueryClient;
const open = () => render(<QueryClientProvider client={client}><AttemptPage /></QueryClientProvider>);

beforeEach(() => {
  vi.useFakeTimers();
  vi.resetAllMocks();
  HTMLDialogElement.prototype.close = () => undefined; // jsdom has no modal dialogs.
  // The same defaults as in app/providers.tsx.
  client = new QueryClient({ defaultOptions: { queries: { retry: 1, staleTime: 30_000 } } });
  PUT.mockResolvedValue({ data: { saved: [] }, response: { status: 200 } });
});
afterEach(() => { cleanup(); client.clear(); focusManager.setFocused(undefined); vi.useRealTimers(); });

it.each([["Reading", reading], ["Listening", listening]])("shows the saved answer after leaving a %s attempt and coming back", async (_, attempt) => {
  GET.mockResolvedValue({ data: attempt });
  const page = open();
  await settle();
  fireEvent.change(input(), { target: { value: "moss" } });
  await settle(500);
  page.unmount();
  await settle(5000);
  GET.mockResolvedValue({ data: { ...attempt, server_now: "2026-01-01T00:20:00Z", answers: [{ question_id: question.id, response: { text: "moss" }, saved_at: "2026-01-01T00:00:01Z" }] } });
  open();
  expect(document.getElementById(`answer-${question.id}`)).toBeNull();
  await settle();
  expect(input().value).toBe("moss");
  if (attempt === reading) expect(screen.getByText(/40:00/)).toBeTruthy();
});

it.each([["Reading", reading], ["Listening", listening]])("keeps a running %s session and its typed answers through background refetches", async (_, attempt) => {
  GET.mockResolvedValue({ data: attempt });
  open();
  await settle();
  const before = input();
  PUT.mockRejectedValue(new TypeError("offline"));
  fireEvent.change(before, { target: { value: "moss" } });
  const refocus = async () => {
    await act(async () => { focusManager.setFocused(false); focusManager.setFocused(true); });
    await settle(5000);
  };
  GET.mockResolvedValue({ data: { ...attempt, server_now: "2026-01-01T00:20:00Z" } });
  await refocus();
  expect(GET).toHaveBeenCalledTimes(2);
  GET.mockRejectedValue(new TypeError("offline"));
  await refocus();
  expect(GET.mock.calls.length).toBeGreaterThan(2);
  expect(input()).toBe(before);
  expect(before.value).toBe("moss");
  if (attempt === reading) expect(screen.getByText(/39:50/)).toBeTruthy();
});

it("says when the attempt cannot be loaded", async () => {
  GET.mockRejectedValue(new TypeError("offline"));
  open();
  await settle(5000);
  expect(screen.getByRole("alert").textContent).toContain("couldn’t load this attempt");
});
