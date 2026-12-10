export const ACCESS_TOKEN_COOKIE = "agentic_ielts_access";
export const protectedPathPrefixes = ["/tests", "/attempts", "/progress"] as const;
export function isProtectedPath(pathname: string) { return protectedPathPrefixes.some((prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`)); }
