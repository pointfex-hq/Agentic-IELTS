// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { academicReadingFixture } from "@/mocks/reading-fixture";
import { saveAnswers } from "@/lib/session/session-api";
import type { QuestionRendererProps } from "@/components/questions/types";
import { ReadingSession } from "./reading-session";

vi.mock("@/lib/session/session-api", async (importOriginal) => ({ ...await importOriginal<typeof import("@/lib/session/session-api")>(), saveAnswers: vi.fn(async () => ({ kind: "saved" })) }));
vi.mock("@/components/questions/registry", () => ({ QuestionRenderer: ({ group, answers, onChange, disabled }: QuestionRendererProps) => <div data-testid="group"><p>{group.instructions}</p>{group.questions.map((q) => <input key={q.id} aria-label={`Answer ${q.number}`} value={answers[q.id] && "text" in answers[q.id]! ? (answers[q.id] as { text: string }).text : ""} onChange={(e) => onChange(q.id, { text: e.target.value })} disabled={disabled} />)}</div> }));
afterEach(cleanup);

describe("Reading session", () => {
  it("switches both panes and preserves answers", () => {
    render(<ReadingSession attempt={academicReadingFixture} />);
    expect(screen.getByRole("button", { name: "Passage 3" })).toBeTruthy();
    expect(screen.getByText("A small trial on a coastal roof")).toBeTruthy();
    expect(screen.getByText("A", { selector: "strong" })).toBeTruthy();
    expect(screen.getAllByTestId("group")).toHaveLength(academicReadingFixture.sections[0].groups.length);
    const input = screen.getAllByRole("textbox")[0];
    fireEvent.change(input, { target: { value: "moss" } });
    fireEvent.click(screen.getByRole("button", { name: "Passage 2" }));
    expect(screen.getByText(academicReadingFixture.sections[1].passage.title)).toBeTruthy();
    expect(screen.getAllByTestId("group")).toHaveLength(academicReadingFixture.sections[1].groups.length);
    fireEvent.click(screen.getByRole("button", { name: "Passage 3" }));
    expect(screen.getAllByTestId("group")).toHaveLength(academicReadingFixture.sections[2].groups.length);
    fireEvent.click(screen.getByRole("button", { name: "Passage 1" }));
    expect((screen.getAllByRole("textbox")[0] as HTMLInputElement).value).toBe("moss");
  });

  it("locks answers on submitted attempts", () => {
    render(<ReadingSession attempt={{ ...academicReadingFixture, status: "submitted" }} />);
    expect(screen.getAllByRole("textbox").every((input) => (input as HTMLInputElement).disabled)).toBe(true);
  });

  it("locks answers when the server deadline has passed", () => {
    render(<ReadingSession attempt={{ ...academicReadingFixture, mode: "exam", deadline_at: "2025-12-31T23:59:59Z" }} />);
    expect(screen.getAllByRole("textbox").every((input) => (input as HTMLInputElement).disabled)).toBe(true);
  });

  it("locks answers when the deadline passes during the session", async () => {
    vi.useFakeTimers();
    render(<ReadingSession attempt={{ ...academicReadingFixture, mode: "exam", deadline_at: "2026-01-01T00:00:02Z" }} />);
    expect((screen.getAllByRole("textbox")[0] as HTMLInputElement).disabled).toBe(false);
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(screen.getAllByRole("textbox").every((input) => (input as HTMLInputElement).disabled)).toBe(true);
    vi.useRealTimers();
  });

  it("opens the current passage when it exists in the attempt", () => {
    render(<ReadingSession attempt={{ ...academicReadingFixture, current_section: 2 }} />);
    expect(screen.getByText(academicReadingFixture.sections[1].passage.title)).toBeTruthy();
  });

  it("shows only the selected passage in practice", () => {
    render(<ReadingSession attempt={{ ...academicReadingFixture, sections: [academicReadingFixture.sections[1]] }} />);
    expect(screen.queryByRole("button", { name: "Passage 1" })).toBeNull();
    expect(screen.getByRole("button", { name: "Passage 2" })).toBeTruthy();
  });

  it("restores a saved answer and batches edits after the debounce", async () => {
    vi.useFakeTimers();
    const question = academicReadingFixture.sections[0].groups[0].questions[0];
    const attempt = { ...academicReadingFixture, answers: [{ question_id: question.id, response: { text: "old" }, saved_at: "2026-01-01T00:00:00Z" }] };
    render(<ReadingSession attempt={attempt} />);
    const input = screen.getAllByRole("textbox")[0] as HTMLInputElement;
    expect(input.value).toBe("old");
    fireEvent.change(input, { target: { value: "new" } });
    await act(async () => { await vi.advanceTimersByTimeAsync(500); });
    expect(saveAnswers).toHaveBeenCalledWith(expect.anything(), attempt.id, expect.arrayContaining([{ question_id: question.id, response: { text: "new" } }]), false);
    vi.useRealTimers();
  });
});
