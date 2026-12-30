"use client";

import { useEffect, useRef, useState } from "react";
import { formatDuration, secondsUntil, timerAnnouncement } from "@/lib/session/session-logic";

const WARNING_SECONDS = 600;

/**
 * Seconds until `deadlineAt`, or null without a deadline. The time comes from the server's
 * `serverNow` plus the browser's monotonic clock, so a wrong or changed computer clock has no effect.
 */
export function useSecondsLeft({ deadlineAt, serverNow, running }: { deadlineAt: string | null; serverNow: string; running: boolean }) {
  const [clock, setClock] = useState(() => ({ serverNow, now: Date.parse(serverNow) }));
  // When this server time arrived. Next hides a page and shows it again later, which runs the effect again.
  const arrival = useRef<{ serverNow: string; at: number }>(null);
  useEffect(() => {
    if (!deadlineAt || !running) return;
    if (arrival.current?.serverNow !== serverNow) arrival.current = { serverNow, at: performance.now() };
    const base = Date.parse(serverNow) - arrival.current.at;
    const timer = window.setInterval(() => setClock({ serverNow, now: base + performance.now() }), 1000);
    return () => window.clearInterval(timer);
  }, [deadlineAt, serverNow, running]);
  return secondsUntil(deadlineAt, clock.serverNow === serverNow ? clock.now : Date.parse(serverNow));
}

export function Timer({ seconds }: { seconds: number }) {
  const warning = seconds < WARNING_SECONDS;
  const spoken = timerAnnouncement(seconds) || (warning ? "less than 10 minutes left" : "");
  return <>
    <p className={"rounded-lg py-2 text-center text-sm font-semibold tabular-nums sm:px-2 sm:text-base " + (warning ? "border-2 border-amber-700 bg-amber-100 text-amber-950" : "border-2 border-transparent bg-brand-soft text-ink")}>
      Time left: {formatDuration(seconds)}
      {warning && seconds > 0 && <span className="mt-1 block text-xs sm:text-sm"><span aria-hidden="true">⚠ </span>Less than 10 minutes</span>}
    </p>
    <p aria-live="polite" className="sr-only">{spoken}</p>
  </>;
}
