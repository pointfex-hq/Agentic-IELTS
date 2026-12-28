// @vitest-environment jsdom
import { act, cleanup, render, screen } from "@testing-library/react";
import { Activity } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Timer, useSecondsLeft } from "./timer";

function Clock({ serverNow, deadlineAt = "2026-01-01T01:00:00Z" }: { serverNow: string; deadlineAt?: string | null }) {
  const seconds = useSecondsLeft({ deadlineAt, serverNow, running: true });
  return seconds === null ? <p>No timer</p> : <Timer seconds={seconds} />;
}
const start = "2026-01-01T00:00:00Z";
const pass = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

beforeEach(() => {
  // This computer's clock is years off. Only the server's time may count.
  vi.useFakeTimers({ now: new Date("2031-05-05T05:05:05Z") });
});
afterEach(() => { cleanup(); vi.useRealTimers(); });

it("counts down from the server time, not from the computer's clock", async () => {
  render(<Clock serverNow={start} />);
  expect(screen.getByText(/60:00/)).toBeTruthy();
  await pass(65_000);
  expect(screen.getByText(/58:55/)).toBeTruthy();
  vi.setSystemTime(new Date("2020-01-01T00:00:00Z"));
  await pass(1000);
  expect(screen.getByText(/58:54/)).toBeTruthy();
});

it("follows a newer server time", async () => {
  const { rerender } = render(<Clock serverNow={start} />);
  await pass(5000);
  rerender(<Clock serverNow="2026-01-01T00:30:00Z" />);
  expect(screen.getByText(/30:00/)).toBeTruthy();
  await pass(1000);
  expect(screen.getByText(/29:59/)).toBeTruthy();
});

it("warns in words below 10 minutes and stops at zero", async () => {
  render(<Clock serverNow="2026-01-01T00:49:59Z" />);
  expect(screen.queryByText("Less than 10 minutes")).toBeNull();
  await pass(1000);
  expect(screen.getByText(/10:00/)).toBeTruthy();
  expect(screen.queryByText("Less than 10 minutes")).toBeNull();
  await pass(1000);
  expect(screen.getByText(/09:59/)).toBeTruthy();
  expect(screen.getByText("Less than 10 minutes")).toBeTruthy();
  expect(screen.getByText("less than 10 minutes left")).toBeTruthy();
  await pass(700_000);
  expect(screen.getByText(/00:00/)).toBeTruthy();
});

it("keeps counting while the page is hidden and shown again", async () => {
  const page = (mode: "visible" | "hidden") => <Activity mode={mode}><Clock serverNow={start} /></Activity>;
  const { rerender } = render(page("visible"));
  await pass(1000);
  rerender(page("hidden"));
  await pass(300_000);
  rerender(page("visible"));
  await pass(1000);
  expect(screen.getByText(/54:58/)).toBeTruthy();
});

it("has no timer without a deadline", () => {
  render(<Clock serverNow={start} deadlineAt={null} />);
  expect(screen.getByText("No timer")).toBeTruthy();
});
