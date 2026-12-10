import { NextResponse, type NextRequest } from "next/server";
import { ACCESS_TOKEN_COOKIE, isProtectedPath } from "@/lib/auth/session";
export function proxy(request: NextRequest) { if (isProtectedPath(request.nextUrl.pathname) && !request.cookies.has(ACCESS_TOKEN_COOKIE)) { const loginUrl = new URL("/login", request.url); loginUrl.searchParams.set("next", request.nextUrl.pathname); return NextResponse.redirect(loginUrl); } return NextResponse.next(); }
export const config = { matcher: ["/tests/:path*", "/attempts/:path*", "/progress/:path*"] };
