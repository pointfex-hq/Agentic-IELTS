import createClient from "openapi-fetch";
import type { paths } from "./schema";

/** Browser path of the Next proxy in front of FastAPI. */
export const API_PROXY_PREFIX = "/api/proxy";

/** A 401 from these means wrong credentials or no session, which a renewal cannot fix. */
const SIGN_IN_PATH = /\/api\/v1\/auth\/(login|refresh)$/;

let renewal: Promise<boolean> | undefined;

/**
 * Renew the 60-minute access cookie from the 7-day refresh cookie. Requests that expire
 * together share one renewal. False means signed out; a renewal that could not be decided
 * (offline, server error) throws, so callers treat it like any other network failure.
 */
function renewSession(refreshUrl: string): Promise<boolean> {
  renewal ??= fetch(new Request(refreshUrl, { method: "POST" })).then((response) => {
    if (response.ok) return true;
    if (response.status === 401) return false;
    throw new Error("session_renewal_failed");
  }).finally(() => { renewal = undefined; });
  return renewal;
}

/**
 * Fetch that survives an expired access cookie, so an attempt longer than the cookie does
 * not lose answers. The API checks the session before it does any work, so sending the
 * same request again after a 401 cannot repeat an action.
 */
export async function fetchWithSession(request: Request): Promise<Response> {
  const { origin, pathname } = new URL(request.url);
  if (SIGN_IN_PATH.test(pathname)) return fetch(request);
  const again = request.clone();
  const response = await fetch(request);
  if (response.status !== 401) return response;
  return await renewSession(`${origin}${API_PROXY_PREFIX}/api/v1/auth/refresh`) ? fetch(again) : response;
}

/** Browser client. The Next proxy adds the httpOnly access cookie server-side. */
export const apiClient = createClient<paths>({ baseUrl: API_PROXY_PREFIX, fetch: fetchWithSession });

/**
 * The API returns some URLs relative to itself, such as local signed audio
 * (`/api/v1/audio/files/...`). The browser reaches those through the proxy.
 * Absolute URLs (S3 presigned audio) are returned unchanged.
 */
export function browserUrl(url: string) {
  return url.startsWith("/api/v1/") ? API_PROXY_PREFIX + url : url;
}
