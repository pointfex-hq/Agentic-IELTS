import type { Client } from "openapi-fetch";

import type { components, paths } from "@/lib/api/schema";

export type ApiClient = Client<paths>;
export type AuthResult = { ok: true } | { ok: false; message: string };

const offline = "We could not reach the server. Check your connection and try again.";
const tooMany = "Too many attempts. Wait a minute and try again.";

/** Where to go after signing in: a same-site path only, never another origin or the auth pages. */
export function safeNextPath(next: string | null | undefined, fallback = "/tests") {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.includes("\\")) return fallback;
  const path = next.split(/[?#]/, 1)[0];
  if (path === "/login" || path === "/register") return fallback;
  return next;
}

export async function signIn(client: ApiClient, credentials: components["schemas"]["Credentials"]): Promise<AuthResult> {
  try {
    const { response } = await client.POST("/api/v1/auth/login", { body: credentials });
    if (response.ok) return { ok: true };
    if (response.status === 401) return { ok: false, message: "The email or password is not correct." };
    if (response.status === 429) return { ok: false, message: tooMany };
    return { ok: false, message: "We could not sign you in. Please try again." };
  } catch {
    return { ok: false, message: offline };
  }
}

/** Create the account, then sign in with the same credentials. */
export async function registerAndSignIn(client: ApiClient, registration: components["schemas"]["Registration"]): Promise<AuthResult> {
  try {
    const { response } = await client.POST("/api/v1/auth/register", { body: registration });
    if (response.status === 409) return { ok: false, message: "An account with this email already exists. Sign in instead." };
    if (response.status === 422) return { ok: false, message: "Enter your name, email and password." };
    if (response.status === 429) return { ok: false, message: tooMany };
    if (!response.ok) return { ok: false, message: "We could not create your account. Please try again." };
  } catch {
    return { ok: false, message: offline };
  }
  return signIn(client, { email: registration.email, password: registration.password });
}

/** Renew the access cookie from the 7-day refresh cookie. False when there is no valid session. */
export async function refreshSession(client: ApiClient): Promise<boolean> {
  try {
    const { response } = await client.POST("/api/v1/auth/refresh");
    return response.ok;
  } catch {
    return false;
  }
}

export function nextPathFromLocation() {
  return safeNextPath(new URLSearchParams(window.location.search).get("next"));
}
