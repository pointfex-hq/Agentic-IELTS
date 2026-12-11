import createClient from "openapi-fetch";
import type { paths } from "./schema";

/** Browser path of the Next proxy in front of FastAPI. */
export const API_PROXY_PREFIX = "/api/proxy";

/** Browser client. The Next proxy adds the httpOnly access cookie server-side. */
export const apiClient = createClient<paths>({ baseUrl: API_PROXY_PREFIX });

/**
 * The API returns some URLs relative to itself, such as local signed audio
 * (`/api/v1/audio/files/...`). The browser reaches those through the proxy.
 * Absolute URLs (S3 presigned audio) are returned unchanged.
 */
export function browserUrl(url: string) {
  return url.startsWith("/api/v1/") ? API_PROXY_PREFIX + url : url;
}
