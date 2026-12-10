import { NextResponse, type NextRequest } from "next/server";
import { ACCESS_TOKEN_COOKIE } from "@/lib/auth/session";

const API_ORIGIN = process.env.API_BASE_URL ?? "http://localhost:8000";
const authPaths = new Set(["api/v1/auth/login", "api/v1/auth/refresh"]);

async function forward(request: NextRequest, context: RouteContext<"/api/proxy/[...path]">) {
  const { path } = await context.params;
  const apiPath = path.join("/");
  const target = new URL(`/${apiPath}`, API_ORIGIN);
  target.search = request.nextUrl.search;
  const headers = new Headers(request.headers);
  headers.delete("host");
  headers.delete("cookie");
  const accessToken = request.cookies.get(ACCESS_TOKEN_COOKIE)?.value;
  if (accessToken) headers.set("authorization", `Bearer ${accessToken}`);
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
    return safeResponse;
  }
  return new NextResponse(response.body, { status: response.status, headers: response.headers });
}

export const GET = forward;
export const POST = forward;
export const PUT = forward;
export const PATCH = forward;
export const DELETE = forward;
