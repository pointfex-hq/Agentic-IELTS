import { NextResponse, type NextRequest } from "next/server";
import { ACCESS_TOKEN_COOKIE, isProtectedPath } from "@/lib/auth/session";
function mockModeEnabled() { return process.env.NODE_ENV !== "production" && process.env.NEXT_PUBLIC_API_MOCKING === "enabled"; }
export function proxy(request: NextRequest) { if (isProtectedPath(request.nextUrl.pathname) && !request.cookies.has(ACCESS_TOKEN_COOKIE) && !mockModeEnabled()) { const loginUrl = new URL("/login", request.url); loginUrl.searchParams.set("next", request.nextUrl.pathname); return NextResponse.redirect(loginUrl); } return NextResponse.next(); }
export const config = { matcher: ["/tests/:path*", "/attempts/:path*", "/progress/:path*"] };
