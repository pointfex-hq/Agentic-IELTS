import { renderToStaticMarkup } from "react-dom/server";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import { NextRequest } from "next/server";
import AppLayout from "@/app/(app)/layout";
import TestsPage from "@/app/(app)/tests/page";
import ProgressPage from "@/app/(app)/progress/page";
import TestPage from "@/app/(app)/tests/[id]/page";
import AttemptPage from "@/app/(app)/attempts/[id]/page";
import ResultPage from "@/app/(app)/attempts/[id]/result/page";
import FeedbackPage from "@/app/(app)/attempts/[id]/feedback/page";
import LoginPage from "@/app/login/page";
import RegisterPage from "@/app/register/page";
import { proxy } from "@/proxy";
import { server } from "@/mocks/server";

beforeAll(() => server.listen());
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe("app shell", () => {
  it("renders each top-level page while MSW serves the mocked API", async () => {
    const response = await fetch("http://localhost/api/proxy/api/v1/tests");
    expect(await response.json()).toHaveLength(1);

    const pages = [
      renderToStaticMarkup(<LoginPage />),
      renderToStaticMarkup(<RegisterPage />),
      renderToStaticMarkup(<AppLayout><TestsPage /></AppLayout>),
      renderToStaticMarkup(<AppLayout><TestPage /></AppLayout>),
      renderToStaticMarkup(<AppLayout><AttemptPage /></AppLayout>),
      renderToStaticMarkup(<AppLayout><ResultPage /></AppLayout>),
      renderToStaticMarkup(<AppLayout><FeedbackPage /></AppLayout>),
      renderToStaticMarkup(<AppLayout><ProgressPage /></AppLayout>),
    ];
    expect(pages.join(" ")).toContain("Listening");
  });

  it("redirects protected routes to login when the cookie is absent", () => {
    const response = proxy(new NextRequest("http://localhost/tests"));
    expect(response.headers.get("location")).toBe("http://localhost/login?next=%2Ftests");
  });

  it("allows a protected route when the httpOnly session cookie is present", () => {
    const response = proxy(new NextRequest("http://localhost/progress", { headers: { cookie: "agentic_ielts_access=token" } }));
    expect(response.headers.get("x-middleware-next")).toBe("1");
  });

  it("allows protected routes in non-production mock mode", () => {
    const previousMocking = process.env.NEXT_PUBLIC_API_MOCKING;
    process.env.NEXT_PUBLIC_API_MOCKING = "enabled";
    expect(proxy(new NextRequest("http://localhost/tests")).headers.get("x-middleware-next")).toBe("1");
    process.env.NEXT_PUBLIC_API_MOCKING = previousMocking;
  });
});
