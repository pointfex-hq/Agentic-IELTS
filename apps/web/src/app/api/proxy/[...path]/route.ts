import { NextResponse, type NextRequest } from "next/server";
import { ACCESS_TOKEN_COOKIE } from "@/lib/auth/session";

const API_ORIGIN = process.env.API_BASE_URL ?? "http://localhost:8000";
const authPaths = new Set(["api/v1/auth/login", "api/v1/auth/refresh"]);
// range and if-range let the audio endpoint answer 206, which seeking and Safari need.
const forwardedHeaders = ["accept", "content-type", "x-admin-key", "range", "if-range"];
const REFRESH_TOKEN_COOKIE = "refresh_token";
const REFRESH_PROXY_PATH = "/api/proxy/api/v1/auth/refresh";

function getRefreshToken(setCookies: string[]) {
  const refreshCookie = setCookies.find((cookie) => cookie.startsWith(`${REFRESH_TOKEN_COOKIE}=`));
  return refreshCookie?.split(";", 1)[0].slice(`${REFRESH_TOKEN_COOKIE}=`.length);
}

function createTarget(path: string[]) {
  if (path[0] !== "api" || path[1] !== "v1" || path.some((segment) => !segment || segment === "." || segment === ".." || /[\\/]/.test(segment))) {
    return null;
  }
  const origin = new URL(API_ORIGIN);
  const target = new URL(origin);
  target.pathname = `/${path.map(encodeURIComponent).join("/")}`;
  return target.origin === origin.origin ? target : null;
}

export async function forward(request: NextRequest, context: RouteContext<"/api/proxy/[...path]">) {
  const { path } = await context.params;
  const apiPath = path.join("/");
  const target = createTarget(path);
  if (!target) return NextResponse.json({ error: { code: "invalid_proxy_path", message: "Invalid API path." } }, { status: 400 });
  target.search = request.nextUrl.search;
  const headers = new Headers();
  for (const header of forwardedHeaders) {
    const value = request.headers.get(header);
    if (value) headers.set(header, value);
  }
  const accessToken = request.cookies.get(ACCESS_TOKEN_COOKIE)?.value;
  if (accessToken) headers.set("authorization", `Bearer ${accessToken}`);
  const refreshToken = request.cookies.get(REFRESH_TOKEN_COOKIE)?.value;
  if (apiPath === "api/v1/auth/refresh" && refreshToken) headers.set("cookie", `${REFRESH_TOKEN_COOKIE}=${refreshToken}`);
  const response = await fetch(target, {
    method: request.method,
    headers,
    body: request.method === "GET" || request.method === "HEAD" ? undefined : request.body,
    // @ts-expect-error: supported by the runtime fetch implementation.
    duplex: "half",
    redirect: "manual",
  });
  if (authPaths.has(apiPath) && response.ok) {
    const token = (await response.json()) as { access_token?: string };
    const safeResponse = NextResponse.json({});
    if (token.access_token) safeResponse.cookies.set(ACCESS_TOKEN_COOKIE, token.access_token, { httpOnly: true, sameSite: "lax", secure: process.env.NODE_ENV === "production", path: "/", maxAge: 60 * 60 });
    const refreshToken = getRefreshToken(response.headers.getSetCookie());
    if (refreshToken) {
      safeResponse.cookies.set(REFRESH_TOKEN_COOKIE, refreshToken, {
        httpOnly: true,
        sameSite: "lax",
        secure: process.env.NODE_ENV === "production",
        path: REFRESH_PROXY_PATH,
        maxAge: 7 * 24 * 60 * 60,
      });
    }
    return safeResponse;
  }
  return new NextResponse(response.body, { status: response.status, headers: response.headers });
}

export const GET = forward;
export const POST = forward;
export const PUT = forward;
export const PATCH = forward;
export const DELETE = forward;
