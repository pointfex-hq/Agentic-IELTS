import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import createClient from "openapi-fetch";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import { isAlreadyPlayedError } from "@/components/player/audio-player";
import type { components, paths } from "@/lib/api/schema";

import { Autosave, type SaveStatus, type Timers } from "../autosave";
import { saveAnswers, sectionAudio, startSection, submitAttempt, type AnswerItem, type ErrorCode, type ItemError } from "../session-api";
import { answersByQuestion } from "../session-logic";

const base = "http://localhost/api/proxy";
const api = `${base}/api/v1/attempts/:id`;
const attemptId = "5b1f6c2e-8a3d-4f7e-9c10-2d4e6f8a0b1c";
const q1 = "0d6f0a44-1c2b-4d3e-8f5a-6b7c8d9e0f10";
const q2 = "1e7a1b55-2d3c-4e4f-9a6b-7c8d9e0f1a21";

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

const keepaliveSeen: boolean[] = [];
// Resolve fetch per request so MSW's interception applies.
const client = createClient<paths>({ baseUrl: base, fetch: (request) => {
  keepaliveSeen.push(request.keepalive);
  return globalThis.fetch(request);
} });

function savedRows(answers: AnswerItem[]) {
  return answers.map((answer) => ({ ...answer, saved_at: "2026-12-12T00:00:00Z" }));
}

function errorBody(code: ErrorCode, items?: ItemError[]) {
  return { error: { code, message: code, items } };
}

/** Records every PUT body; answers each request with the next reply, then with 200. */
function answersEndpoint(...replies: (() => Response)[]) {
  const bodies: AnswerItem[][] = [];
  server.use(http.put(`${api}/answers`, async ({ request }) => {
    const { answers } = await request.json() as { answers: AnswerItem[] };
    bodies.push(answers);
    return replies.shift()?.() ?? HttpResponse.json(savedRows(answers));
  }));
  return bodies;
}

function manualTimers() {
  const scheduled: { id: number; ms: number; callback: () => void }[] = [];
  let next = 0;
  const timers: Timers = {
    set: (callback, ms) => {
      next += 1;
      scheduled.push({ id: next, ms, callback });
      return next;
    },
    clear: (handle) => {
      const index = scheduled.findIndex(({ id }) => id === handle);
      if (index >= 0) scheduled.splice(index, 1);
    },
  };
  return { timers, scheduled };
}

function setup() {
  const { timers, scheduled } = manualTimers();
  const statuses: SaveStatus[] = [];
  const rejected: ItemError[][] = [];
  const stopped: (ErrorCode | undefined)[] = [];
  const autosave = new Autosave({
    save: (batch, keepalive) => saveAnswers(client, attemptId, batch, keepalive),
    onStatus: (status) => statuses.push(status),
    onRejected: (items) => rejected.push(items),
    onStopped: (code) => stopped.push(code),
    timers,
  });
  /** Fire the next timer and wait for the save it starts. */
  const fire = async () => {
    const timer = scheduled.shift();
    if (!timer) throw new Error("no timer scheduled");
    timer.callback();
    await autosave.idle();
    return timer.ms;
  };
  return { autosave, scheduled, statuses, rejected, stopped, fire };
}

describe("autosave against the batch endpoint (MSW)", () => {
  it("batches edits made within 500 ms into one request with the latest values", async () => {
    const bodies = answersEndpoint();
    const { autosave, scheduled, statuses, fire } = setup();
    autosave.set(q1, { text: "pul" });
    autosave.set(q1, { text: "pulp" });
    autosave.set(q2, { choice: "B" });
    expect(statuses).toEqual(["saving"]);
    expect(bodies).toHaveLength(0);
    expect(scheduled.map(({ ms }) => ms)).toEqual([500]);
    await fire();
    expect(bodies).toEqual([[{ question_id: q1, response: { text: "pulp" } }, { question_id: q2, response: { choice: "B" } }]]);
    expect(statuses).toEqual(["saving", "saved"]);
    expect(autosave.hasPending).toBe(false);
  });

  it("keeps answers while offline and retries with backoff until the server is back", async () => {
    const bodies = answersEndpoint(() => HttpResponse.error(), () => HttpResponse.error(), () => HttpResponse.json(errorBody("not_implemented"), { status: 503 }));
    const { autosave, scheduled, statuses, fire } = setup();
    autosave.set(q1, { text: "pulp" });
    await fire();
    expect(scheduled.map(({ ms }) => ms)).toEqual([1000]);
    // A new edit while offline does not shorten the backoff.
    autosave.set(q2, { text: "glue" });
    expect(scheduled.map(({ ms }) => ms)).toEqual([1000]);
    expect(await fire()).toBe(1000);
    expect(await fire()).toBe(2000);
    expect(await fire()).toBe(4000);
    expect(scheduled).toEqual([]);
    expect(bodies).toHaveLength(4);
    expect(bodies[3]).toEqual([{ question_id: q1, response: { text: "pulp" } }, { question_id: q2, response: { text: "glue" } }]);
    expect(statuses).toEqual(["saving", "offline", "saving", "offline", "saving", "offline", "saving", "saved"]);
  });

  it("drops an answer the server rejects and saves the rest", async () => {
    const items: ItemError[] = [{ question_id: q2, code: "answer_not_editable" }];
    const bodies = answersEndpoint(() => HttpResponse.json(errorBody("invalid_answer_payload", items), { status: 422 }));
    const { autosave, rejected, statuses, fire } = setup();
    autosave.set(q1, { text: "pulp" });
    autosave.set(q2, { choice: "C" });
    await fire();
    expect(rejected).toEqual([items]);
    expect(bodies[1]).toEqual([{ question_id: q1, response: { text: "pulp" } }]);
    expect(statuses.at(-1)).toBe("saved");
    expect(autosave.hasPending).toBe(false);
  });

  it("keeps an answer that changed while its save was in flight", async () => {
    let release = () => {};
    const gate = new Promise<void>((resolve) => { release = resolve; });
    const bodies: AnswerItem[][] = [];
    server.use(http.put(`${api}/answers`, async ({ request }) => {
      const { answers } = await request.json() as { answers: AnswerItem[] };
      bodies.push(answers);
      if (bodies.length === 1) await gate;
      return HttpResponse.json(savedRows(answers));
    }));
    const { autosave, statuses } = setup();
    autosave.set(q1, { text: "pul" });
    const saving = autosave.flush();
    await vi.waitFor(() => expect(bodies).toHaveLength(1));
    autosave.set(q1, { text: "pulp" });
    release();
    expect(await saving).toBe(true);
    expect(bodies[1]).toEqual([{ question_id: q1, response: { text: "pulp" } }]);
    expect(statuses).toEqual(["saving", "saved"]);
  });

  it("stops without retrying when the attempt was already submitted", async () => {
    answersEndpoint(() => HttpResponse.json(errorBody("attempt_already_submitted"), { status: 409 }));
    const { autosave, scheduled, stopped, statuses, fire } = setup();
    autosave.set(q1, { text: "pulp" });
    await fire();
    expect(stopped).toEqual(["attempt_already_submitted"]);
    expect(statuses.at(-1)).toBe("stopped");
    autosave.set(q2, { text: "glue" });
    expect(scheduled).toEqual([]);
  });

  it("sends pending answers with keepalive when the page hides", async () => {
    const bodies = answersEndpoint();
    const { autosave } = setup();
    autosave.set(q1, { text: "pulp" });
    keepaliveSeen.length = 0;
    autosave.flushOnExit();
    await vi.waitFor(() => expect(bodies).toHaveLength(1));
    expect(keepaliveSeen).toEqual([true]);
  });
});

describe("session requests (MSW)", () => {
  it("restores saved answers after a reload", async () => {
    const saved = [{ question_id: q1, response: { text: "pulp" }, saved_at: "2026-12-12T00:00:00Z" }, { question_id: q2, response: { choice: "" }, saved_at: "2026-12-12T00:00:00Z" }];
    server.use(http.get(api, () => HttpResponse.json({ id: attemptId, answers: saved })));
    const { data } = await client.GET("/api/v1/attempts/{id}", { params: { path: { id: attemptId } } });
    expect(answersByQuestion(data?.answers ?? [])).toEqual({ [q1]: { text: "pulp" }, [q2]: { choice: "" } });
  });

  it("saves pending answers before submitting", async () => {
    const calls: string[] = [];
    server.use(
      http.put(`${api}/answers`, async ({ request }) => {
        calls.push("save");
        const { answers } = await request.json() as { answers: AnswerItem[] };
        return HttpResponse.json(savedRows(answers));
      }),
      http.post(`${api}/submit`, () => {
        calls.push("submit");
        return HttpResponse.json({ attempt_id: attemptId });
      }),
    );
    const { autosave } = setup();
    autosave.set(q1, { text: "pulp" });
    expect(await submitAttempt(client, attemptId, () => autosave.flush())).toEqual({ ok: true });
    expect(calls).toEqual(["save", "submit"]);
  });

  it("does not submit while answers cannot be saved", async () => {
    const submit = vi.fn(() => HttpResponse.json({}));
    server.use(http.put(`${api}/answers`, () => HttpResponse.error()), http.post(`${api}/submit`, submit));
    const { autosave } = setup();
    autosave.set(q1, { text: "pulp" });
    expect(await submitAttempt(client, attemptId, () => autosave.flush())).toEqual({ ok: false, code: undefined });
    expect(submit).not.toHaveBeenCalled();
  });

  it("treats an attempt that is already submitted as submitted", async () => {
    server.use(http.post(`${api}/submit`, () => HttpResponse.json(errorBody("attempt_already_submitted"), { status: 409 })));
    expect(await submitAttempt(client, attemptId, async () => true)).toEqual({ ok: true });
  });

  it("returns the server deadline when a section starts", async () => {
    const section = { section_no: 2, instructions: "", groups: [], started_at: "2026-12-12T00:00:00Z", deadline_at: "2026-12-12T00:08:00Z" } satisfies components["schemas"]["AttemptSection"];
    server.use(http.post(`${api}/sections/:n/start`, () => HttpResponse.json(section)));
    expect((await startSection(client, attemptId, 2)).deadline_at).toBe("2026-12-12T00:08:00Z");
  });

  it("passes 403 audio_already_played to the player as its error code", async () => {
    server.use(http.get(`${api}/sections/:n/audio`, () => HttpResponse.json(errorBody("audio_already_played"), { status: 403 })));
    const failure = await sectionAudio(client, attemptId, 1).catch((error: unknown) => error);
    expect(failure).toBeInstanceOf(Error);
    expect(isAlreadyPlayedError(failure)).toBe(true);
  });
});
