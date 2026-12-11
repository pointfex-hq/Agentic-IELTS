import type { Client } from "openapi-fetch";

import type { components, paths } from "@/lib/api/schema";

export type ApiClient = Client<paths>;
export type ErrorCode = components["schemas"]["ErrorCode"];
export type ItemError = components["schemas"]["ItemError"];
export type AnswerItem = components["schemas"]["AnswerItem"];
export type AttemptSection = components["schemas"]["AttemptSection"];

/** MASTER_CONTEXT §7: `PUT /attempts/{id}/answers` takes at most 40 answers. */
export const MAX_BATCH = 40;

export type SaveResult =
  /** Every answer in the batch was stored. */
  | { kind: "saved" }
  /** Nothing was stored; these answers will never be accepted, the others can be sent again. */
  | { kind: "rejected"; items: ItemError[] }
  /** The attempt can no longer be saved to (submitted, signed out, not found). */
  | { kind: "stopped"; code: ErrorCode | undefined }
  /** Network failure or a server error: retry later. */
  | { kind: "offline" };

export function apiErrorCode(error: unknown): ErrorCode | undefined {
  return (error as { error?: { code?: ErrorCode } } | undefined)?.error?.code;
}

function itemErrors(error: unknown): ItemError[] {
  return (error as { error?: { items?: ItemError[] | null } } | undefined)?.error?.items ?? [];
}

function isRetryableStatus(status: number) {
  return status >= 500 || status === 408 || status === 429;
}

export async function saveAnswers(client: ApiClient, attemptId: string, batch: AnswerItem[], keepalive = false): Promise<SaveResult> {
  try {
    const { data, error, response } = await client.PUT("/api/v1/attempts/{id}/answers", {
      params: { path: { id: attemptId } },
      body: { answers: batch },
      keepalive,
    });
    if (data) return { kind: "saved" };
    if (isRetryableStatus(response.status)) return { kind: "offline" };
    const items = itemErrors(error);
    if (items.length) return { kind: "rejected", items };
    return { kind: "stopped", code: apiErrorCode(error) };
  } catch {
    return { kind: "offline" };
  }
}

/** Errors carry the API error code as the message, as the AudioPlayer expects (L-35). */
export async function startSection(client: ApiClient, attemptId: string, sectionNo: number): Promise<AttemptSection> {
  const { data, error } = await client.POST("/api/v1/attempts/{id}/sections/{n}/start", { params: { path: { id: attemptId, n: sectionNo } } });
  if (!data) throw new Error(apiErrorCode(error) ?? "section_not_started");
  return data;
}

export async function sectionAudio(client: ApiClient, attemptId: string, sectionNo: number) {
  const { data, error } = await client.GET("/api/v1/attempts/{id}/sections/{n}/audio", { params: { path: { id: attemptId, n: sectionNo } } });
  if (!data) throw new Error(apiErrorCode(error) ?? "audio_error");
  return data;
}

export type SubmitResult = { ok: true } | { ok: false; code: ErrorCode | undefined };

/** Save what is left, then submit. An attempt that is already submitted counts as done. */
export async function submitAttempt(client: ApiClient, attemptId: string, flush: () => Promise<boolean>): Promise<SubmitResult> {
  if (!await flush()) return { ok: false, code: undefined };
  try {
    const { data, error } = await client.POST("/api/v1/attempts/{id}/submit", { params: { path: { id: attemptId } } });
    const code = apiErrorCode(error);
    if (data || code === "attempt_already_submitted") return { ok: true };
    return { ok: false, code };
  } catch {
    return { ok: false, code: undefined };
  }
}
