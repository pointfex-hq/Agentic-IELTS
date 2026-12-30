// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { academicReadingFixture } from "@/mocks/reading-fixture";
import { ReadingSession } from "./reading-session";

const { push, PUT, POST } = vi.hoisted(() => ({ push: vi.fn(), PUT: vi.fn(), POST: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/lib/api/client", () => ({ apiClient: { PUT, POST } }));

const exam = { ...academicReadingFixture, mode: "exam" as const, deadline_at: "2026-01-01T00:00:03Z" };
const text = academicReadingFixture.sections[0].groups.find(({ type }) => type === "sentence_completion")!.questions[0];
const resultPath = `/attempts/${exam.id}/result`;
const refused = (status: number, code: string, items?: { question_id: string; code: string }[]) => ({ error: { error: { code, items } }, response: { status } });
const pass = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const input = () => document.getElementById(`answer-${text.id}`) as HTMLInputElement;
const type = (value: string) => fireEvent.change(input(), { target: { value } });
const click = (name: string) => act(async () => { fireEvent.click(screen.getByRole("button", { name })); });
/** The session's own messages. Question types without a renderer show an alert too. */
const errors = () => screen.queryAllByRole("alert").map((alert) => alert.textContent).filter((message) => !message.startsWith("Unsupported"));
const resultLink = () => screen.queryByRole("link", { name: "See your result" });

beforeEach(() => {
  vi.useFakeTimers();
  vi.resetAllMocks();
  PUT.mockResolvedValue({ data: { saved: [] }, response: { status: 200 } });
  POST.mockResolvedValue({ data: {}, response: { status: 200 } });
  // jsdom has no modal dialogs.
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; fireEvent(this, new Event("close")); };
});
afterEach(() => { cleanup(); vi.useRealTimers(); });

describe("automatic submit at zero", () => {
  it.each([["once", false], ["once in strict mode", true]])("saves pending answers, submits %s and links to the result", async (_, strict) => {
    const session = (attempt: typeof exam) => strict ? <StrictMode><ReadingSession attempt={attempt} /></StrictMode> : <ReadingSession attempt={attempt} />;
    const { rerender } = render(session(exam));
    await pass(2900);
    expect(POST).not.toHaveBeenCalled();
    type("moss");
    await pass(100);
    expect(POST).toHaveBeenCalledExactlyOnceWith("/api/v1/attempts/{id}/submit", { params: { path: { id: exam.id } } });
    expect(PUT).toHaveBeenCalledTimes(1);
    expect(PUT.mock.calls[0][1].body.answers).toEqual([{ question_id: text.id, response: { text: "moss" } }]);
    expect(PUT.mock.invocationCallOrder[0]).toBeLessThan(POST.mock.invocationCallOrder[0]);
    expect(resultLink()?.getAttribute("href")).toBe(resultPath);
    expect(push).not.toHaveBeenCalled();
    expect(input().disabled).toBe(true);
    rerender(session({ ...exam, server_now: "2026-01-01T00:00:04Z" }));
    await pass(60_000);
    expect(POST).toHaveBeenCalledTimes(1);
  });

  it("submits an exam that is opened after its deadline", async () => {
    render(<StrictMode><ReadingSession attempt={{ ...exam, server_now: "2026-01-01T02:00:00Z" }} /></StrictMode>);
    await pass(0);
    expect(POST).toHaveBeenCalledTimes(1);
    expect(resultLink()).toBeTruthy();
  });

  it("waits for answers it could not save, then submits once", async () => {
    PUT.mockRejectedValue(new TypeError("offline"));
    render(<ReadingSession attempt={exam} />);
    type("moss");
    await pass(3000);
    expect(screen.getByText("Offline, retrying")).toBeTruthy();
    expect(errors()).toEqual([expect.stringContaining("not saved yet")]);
    expect(POST).not.toHaveBeenCalled();
    PUT.mockResolvedValue({ data: { saved: [] }, response: { status: 200 } });
    await pass(30_000);
    expect(POST).toHaveBeenCalledTimes(1);
    expect(resultLink()).toBeTruthy();
  });

  it("submits without the answers the server refuses after the grace period, and names them", async () => {
    PUT.mockResolvedValue(refused(409, "answer_not_editable", [{ question_id: text.id, code: "answer_not_editable" }]));
    render(<ReadingSession attempt={exam} />);
    await pass(2900);
    type("moss");
    await pass(100);
    expect(POST).toHaveBeenCalledTimes(1);
    expect(resultLink()).toBeTruthy();
    expect(errors()).toEqual([`Question ${text.number}: answers are closed, so the change was not saved.`]);
  });

  it("leaves a button after a failed request and does not repeat it alone", async () => {
    POST.mockRejectedValueOnce(new TypeError("offline"));
    render(<ReadingSession attempt={exam} />);
    await pass(60_000);
    expect(POST).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Time is up. Your answers are locked.")).toBeTruthy();
    expect(errors()).toEqual([expect.stringContaining("could not submit")]);
    await click("Submit attempt");
    expect(POST).toHaveBeenCalledTimes(2);
    expect(push).toHaveBeenCalledExactlyOnceWith(resultPath);
  });

  it("treats an attempt that was already submitted as done", async () => {
    POST.mockResolvedValue(refused(409, "attempt_already_submitted"));
    render(<ReadingSession attempt={exam} />);
    await pass(3000);
    expect(resultLink()).toBeTruthy();
    expect(errors()).toEqual([]);
  });

  it("does not submit again while a submit by hand is running", async () => {
    let finish: (value: unknown) => void = () => undefined;
    POST.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    render(<ReadingSession attempt={exam} />);
    await click("Review and submit");
    await click("Confirm submit");
    await pass(5000);
    expect(POST).toHaveBeenCalledTimes(1);
    await act(async () => { finish({ data: {}, response: { status: 200 } }); });
    await pass(5000);
    expect(POST).toHaveBeenCalledTimes(1);
    expect(push).toHaveBeenCalledExactlyOnceWith(resultPath);
  });

  it("never submits a practice attempt alone", async () => {
    render(<ReadingSession attempt={academicReadingFixture} />);
    await pass(4_000_000);
    expect(POST).not.toHaveBeenCalled();
    expect(screen.queryByText(/Time left/)).toBeNull();
  });
});

describe("submit by hand", () => {
  it("lists unanswered and flagged questions, saves, submits and opens the result", async () => {
    render(<ReadingSession attempt={academicReadingFixture} />);
    type("moss");
    await click(`Flag question ${text.number}`);
    await click("Review and submit");
    const dialog = screen.getByRole("dialog", { name: "Ready to submit?" });
    expect(document.activeElement).toBe(within(dialog).getByRole("heading"));
    expect(within(dialog).getByText(/^39 question\(s\) are unanswered: 1, 2, /).textContent).not.toMatch(new RegExp(`[ ,]${text.number}[,.]`));
    expect(within(dialog).getByText(`Flagged for review: ${text.number}.`)).toBeTruthy();
    await click("Confirm submit");
    expect(PUT.mock.invocationCallOrder[0]).toBeLessThan(POST.mock.invocationCallOrder[0]);
    expect(push).toHaveBeenCalledExactlyOnceWith(resultPath);
  });

  it("shows a failure inside the dialog and keeps the answers editable", async () => {
    POST.mockResolvedValue(refused(500, "internal_error"));
    render(<ReadingSession attempt={academicReadingFixture} />);
    await click("Review and submit");
    await click("Confirm submit");
    expect(within(screen.getByRole("dialog")).getByRole("alert").textContent).toContain("could not submit");
    expect(errors()).toHaveLength(1);
    expect(push).not.toHaveBeenCalled();
    expect(input().disabled).toBe(false);
    await click("Back to answers");
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

it("locks the answers and offers a submit button after 409 answer_not_editable", async () => {
  PUT.mockResolvedValue(refused(409, "answer_not_editable", [{ question_id: text.id, code: "answer_not_editable" }]));
  render(<ReadingSession attempt={{ ...exam, deadline_at: "2026-01-01T00:10:00Z" }} />);
  type("moss");
  await pass(500);
  expect(input().disabled).toBe(true);
  expect(screen.getByText(/^Your answers can no longer be changed/)).toBeTruthy();
  expect(POST).not.toHaveBeenCalled();
  await click("Submit attempt");
  expect(POST).toHaveBeenCalledTimes(1);
  expect(push).toHaveBeenCalledExactlyOnceWith(resultPath);
});

it("asks a signed-out learner to sign in, also when they submit", async () => {
  PUT.mockResolvedValue(refused(401, "not_authenticated"));
  render(<ReadingSession attempt={academicReadingFixture} />);
  type("moss");
  await pass(500);
  expect(errors()).toEqual([expect.stringContaining("Sign in again")]);
  expect(input().disabled).toBe(true);
  await click("Review and submit");
  await click("Confirm submit");
  expect(within(screen.getByRole("dialog")).getByRole("alert").textContent).toContain("Sign in again");
  expect(POST).not.toHaveBeenCalled();
});

it("links a submitted attempt to its result, also when it was submitted elsewhere", async () => {
  const { unmount } = render(<ReadingSession attempt={{ ...academicReadingFixture, status: "submitted" }} />);
  expect(resultLink()?.getAttribute("href")).toBe(resultPath);
  expect(screen.queryByRole("button", { name: "Review and submit" })).toBeNull();
  unmount();
  PUT.mockResolvedValue(refused(409, "attempt_already_submitted"));
  render(<ReadingSession attempt={academicReadingFixture} />);
  type("moss");
  await pass(500);
  expect(resultLink()).toBeTruthy();
  expect(input().disabled).toBe(true);
});

it("shows Saving immediately and waits for the server before showing Saved", async () => {
  let finish: (value: unknown) => void = () => undefined;
  PUT.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
  render(<ReadingSession attempt={academicReadingFixture} />);
  expect(screen.getByText("Saved")).toBeTruthy();
  type("moss");
  expect(screen.getByText("Saving...")).toBeTruthy();
  await pass(250);
  expect(PUT).not.toHaveBeenCalled();
  expect(screen.getByText("Saving...")).toBeTruthy();
  await pass(250);
  expect(PUT).toHaveBeenCalledTimes(1);
  expect(screen.getByText("Saving...")).toBeTruthy();
  await act(async () => { finish({ data: { saved: [] }, response: { status: 200 } }); });
  expect(screen.getByText("Saved")).toBeTruthy();
});

it("keeps the offline warning while editing and retries the latest answer", async () => {
  PUT.mockRejectedValueOnce(new TypeError("offline"));
  render(<ReadingSession attempt={academicReadingFixture} />);
  type("mos");
  await pass(500);
  expect(screen.getByText("Offline, retrying")).toBeTruthy();
  type("moss");
  expect(screen.getByText("Offline, retrying")).toBeTruthy();
  await pass(1000);
  expect(PUT).toHaveBeenCalledTimes(2);
  expect(PUT.mock.calls[1][1].body.answers).toEqual([{ question_id: text.id, response: { text: "moss" } }]);
  expect(screen.getByText("Saved")).toBeTruthy();
});
