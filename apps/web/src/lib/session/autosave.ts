import type { Answer } from "@/components/questions/types";

import { MAX_BATCH, type AnswerItem, type ErrorCode, type ItemError, type SaveResult } from "./session-api";

export type SaveStatus = "saved" | "saving" | "offline" | "stopped";

export type Timers = {
  set: (callback: () => void, ms: number) => unknown;
  clear: (handle: unknown) => void;
};

export type AutosaveOptions = {
  save: (batch: AnswerItem[], keepalive: boolean) => Promise<SaveResult>;
  onStatus: (status: SaveStatus) => void;
  onRejected: (items: ItemError[]) => void;
  onStopped: (code: ErrorCode | undefined) => void;
  debounceMs?: number;
  timers?: Timers;
};

const browserTimers: Timers = {
  set: (callback, ms) => globalThis.setTimeout(callback, ms),
  clear: (handle) => globalThis.clearTimeout(handle as ReturnType<typeof setTimeout>),
};

/** 1 s, 2 s, 4 s … capped at 30 s. */
export function retryDelay(failures: number) {
  return Math.min(30_000, 1_000 * 2 ** Math.max(0, failures - 1));
}

/**
 * Local answer store for one attempt (MASTER_CONTEXT §12): debounced batch saves,
 * retry with backoff while offline, and answers the server rejects are dropped.
 */
export class Autosave {
  private readonly pending = new Map<string, Answer>();
  private readonly timers: Timers;
  private timer: unknown;
  /** Saves run one at a time, in order. */
  private queue: Promise<boolean> = Promise.resolve(true);
  private failures = 0;
  private stopped = false;

  constructor(private readonly options: AutosaveOptions) {
    this.timers = options.timers ?? browserTimers;
  }

  get hasPending() {
    return this.pending.size > 0;
  }

  set(questionId: string, answer: Answer) {
    if (this.stopped) return;
    const firstPending = !this.hasPending;
    this.pending.set(questionId, answer);
    if (firstPending) this.options.onStatus("saving");
    // While offline the backoff timer decides when to try again.
    if (this.failures === 0 || this.timer === undefined) this.schedule(this.failures ? retryDelay(this.failures) : this.options.debounceMs ?? 500);
  }

  /** Save everything pending now. Resolves true once nothing is left to save. */
  flush(): Promise<boolean> {
    this.cancel();
    const next = this.queue.then(() => this.drain());
    this.queue = next.catch(() => false);
    return next;
  }

  /** Resolves once the saves already queued have finished. */
  async idle(): Promise<void> {
    await this.queue;
  }

  /** Page is going away: send what is pending with `keepalive`, without waiting. */
  flushOnExit() {
    if (!this.pending.size || this.stopped) return;
    void this.options.save(this.batch(), true);
  }

  dispose() {
    this.cancel();
  }

  private async drain(): Promise<boolean> {
    while (this.pending.size && !this.stopped) {
      if (!await this.saveOnce()) return false;
    }
    return !this.stopped;
  }

  private batch(): AnswerItem[] {
    return [...this.pending].slice(0, MAX_BATCH).map(([question_id, response]) => ({ question_id, response }));
  }

  private schedule(ms: number) {
    this.cancel();
    this.timer = this.timers.set(() => {
      this.timer = undefined;
      void this.flush();
    }, ms);
  }

  private cancel() {
    if (this.timer === undefined) return;
    this.timers.clear(this.timer);
    this.timer = undefined;
  }

  private async saveOnce(): Promise<boolean> {
    const batch = this.batch();
    // The first edit already signalled saving. Only a retry needs to clear the offline status.
    if (this.failures > 0) this.options.onStatus("saving");
    const result = await this.options.save(batch, false);
    if (result.kind === "offline") {
      this.failures += 1;
      this.options.onStatus("offline");
      this.schedule(retryDelay(this.failures));
      return false;
    }
    if (result.kind === "stopped") {
      this.stopped = true;
      this.cancel();
      this.options.onStatus("stopped");
      this.options.onStopped(result.code);
      return false;
    }
    this.failures = 0;
    const rejected = new Set(result.kind === "rejected" ? result.items.map(({ question_id }) => question_id) : []);
    let dropped = 0;
    for (const { question_id, response } of batch) {
      // An answer edited while this request was in flight stays pending.
      if (this.pending.get(question_id) !== response) continue;
      if (result.kind === "saved" || rejected.has(question_id)) {
        this.pending.delete(question_id);
        dropped += 1;
      }
    }
    if (result.kind === "rejected") {
      this.options.onRejected(result.items);
      if (dropped === 0) {
        // Every rejected answer changed meanwhile: send the new values after the usual pause.
        this.schedule(this.options.debounceMs ?? 500);
        return false;
      }
    }
    if (!this.pending.size) this.options.onStatus("saved");
    return true;
  }
}
