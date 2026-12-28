// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { ComponentProps } from "react";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import AttemptPage from "@/app/(app)/attempts/[id]/page";
import TestPage from "@/app/(app)/tests/[id]/page";
import { generateMetadata } from "@/app/(app)/tests/page";
import { readingTestFixtures, testFixture } from "@/mocks/fixtures";
import { server } from "@/mocks/server";

import { TestCatalog } from "../test-catalog";

const navigation = vi.hoisted(() => ({ url: "/tests", push: vi.fn(), listeners: new Set<() => void>() }));

vi.mock("next/navigation", async () => {
  const { useSyncExternalStore } = await import("react");
  const useUrl = () => new URL(useSyncExternalStore(
    (listener) => { navigation.listeners.add(listener); return () => navigation.listeners.delete(listener); },
    () => navigation.url,
  ), "http://localhost");
  return {
    useRouter: () => ({ push: navigation.push }),
    useSearchParams: () => useUrl().searchParams,
    useParams: () => ({ id: useUrl().pathname.split("/")[2] }),
  };
});
vi.mock("next/link", () => ({
  default: ({ href, scroll, ...props }: ComponentProps<"a"> & { scroll?: boolean }) => <a {...props} data-scroll={scroll} href={href} onClick={(event) => {
    event.preventDefault();
    navigation.url = String(href);
    navigation.listeners.forEach((listener) => listener());
  }} />,
}));
vi.mock("@/lib/api/client", async () => {
  const { default: createClient } = await import("openapi-fetch");
  return { apiClient: createClient({ baseUrl: "http://localhost/api/proxy", fetch: (request) => globalThis.fetch(request) }) };
});

const api = "http://localhost/api/proxy/api/v1";
const [academic, general] = readingTestFixtures;
let requests: { method: string; path: string; body: string }[] = [];

beforeAll(() => {
  server.listen({ onUnhandledFrame: "error" });
  server.events.on("request:start", async ({ request }) => {
    const { pathname, search } = new URL(request.url);
    const entry = { method: request.method, path: pathname.replace("/api/proxy/api/v1", "") + search, body: "" };
    requests.push(entry);
    entry.body = await request.clone().text();
  });
});
beforeEach(() => { navigation.url = "/tests"; navigation.push.mockReset(); requests = []; });
afterEach(() => { cleanup(); server.resetHandlers(); });
afterAll(() => server.close());

const show = (page: React.ReactNode) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{page}</QueryClientProvider>,
);
const openTest = async (id: string) => {
  navigation.url = `/tests/${id}`;
  show(<TestPage />);
  await screen.findByRole("heading", { level: 1 });
};
const link = (name: string) => screen.getByRole("link", { name });
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
const startedBody = async () => {
  await waitFor(() => expect(navigation.push).toHaveBeenCalledTimes(1));
  const posts = requests.filter(({ method }) => method === "POST");
  expect(posts.map(({ path }) => path)).toEqual(["/attempts"]);
  return JSON.parse(posts[0].body) as unknown;
};

describe("catalog filters", () => {
  it("sends the chosen module and exam type and lists the matching tests", async () => {
    show(<TestCatalog />);
    await screen.findByRole("heading", { name: testFixture.title });
    expect(requests.at(-1)?.path).toBe("/tests?module=listening");
    expect(link("Listening").getAttribute("aria-current")).toBe("true");
    expect(screen.queryByRole("navigation", { name: "Exam type" })).toBeNull();

    fireEvent.click(link("Reading"));
    await screen.findByRole("heading", { name: academic.title });
    expect(requests.at(-1)?.path).toBe("/tests?module=reading&exam_type=academic");
    expect(screen.getByRole("heading", { level: 1, name: "Reading tests" })).toBeTruthy();
    expect(screen.getByText("3 passages")).toBeTruthy();
    expect(link("Academic").getAttribute("aria-current")).toBe("true");
    expect(link(`Open test ${academic.title}`).getAttribute("href")).toBe(`/tests/${academic.id}`);

    fireEvent.click(link("General Training"));
    await screen.findByRole("heading", { name: general.title });
    expect(requests.at(-1)?.path).toBe("/tests?module=reading&exam_type=general");
    expect(screen.queryByRole("heading", { name: academic.title })).toBeNull();
    expect(link("Academic").getAttribute("aria-current")).toBeNull();
  });

  it("shows an error and loads again on request", async () => {
    server.use(http.get(`${api}/tests`, () => HttpResponse.json({ error: { code: "not_found", message: "Not found." } }, { status: 500 }), { once: true }));
    navigation.url = "/tests?module=reading";
    show(<TestCatalog />);
    expect((await screen.findByRole("alert")).textContent).toBe("We couldn’t load the tests.");
    fireEvent.click(button("Try again"));
    expect(await screen.findByRole("heading", { name: academic.title })).toBeTruthy();
  });

  it("titles the page after the module", async () => {
    const title = (query: Record<string, string>) => generateMetadata({ params: Promise.resolve({}), searchParams: Promise.resolve(query) });
    expect(await title({})).toEqual({ title: "Listening tests" });
    expect(await title({ module: "reading" })).toEqual({ title: "Reading tests" });
  });
});

describe("start a Reading test", () => {
  it("shows the exam type, the three passages and the exam rule", async () => {
    await openTest(academic.id);
    expect(screen.getByText("Reading test · Academic")).toBeTruthy();
    const passages = screen.getAllByRole("listitem");
    expect(passages).toHaveLength(3);
    expect(within(passages[0]).getByRole("heading", { name: "Passage 1: A small trial on a coastal roof" })).toBeTruthy();
    expect(within(passages[0]).getByText("13 questions")).toBeTruthy();
    expect(within(passages[0]).getByText("Question types: Matching headings, True, false, not given")).toBeTruthy();
    expect(screen.getByText("One 60-minute timer for all passages, no pauses.")).toBeTruthy();
  });

  it("starts the full test in exam mode and opens its session", async () => {
    await openTest(academic.id);
    fireEvent.click(button("Full test (60 minutes)"));
    expect(await startedBody()).toEqual({ test_id: academic.id, mode: "exam", section_nos: [1, 2, 3] });

    navigation.url = navigation.push.mock.calls[0][0] as string;
    expect(navigation.url).toMatch(/^\/attempts\/[a-f0-9-]+$/);
    cleanup();
    show(<AttemptPage />);
    expect(await screen.findByRole("heading", { name: "Reading session" })).toBeTruthy();
  });

  it("starts practice with the chosen passages in order", async () => {
    await openTest(general.id);
    fireEvent.click(screen.getByRole("checkbox", { name: "Passage 1" }));
    expect(button("Practice a passage").disabled).toBe(true);
    fireEvent.click(screen.getByRole("checkbox", { name: "Passage 3" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Passage 2" }));
    fireEvent.click(button("Practice a passage"));
    expect(await startedBody()).toEqual({ test_id: general.id, mode: "practice", section_nos: [2, 3] });
  });

  it("shows the API text for invalid sections and allows another try", async () => {
    const message = "The selected sections are not valid for this mode.";
    server.use(http.post(`${api}/attempts`, () => HttpResponse.json({ error: { code: "invalid_sections", message } }, { status: 422 })));
    await openTest(academic.id);
    fireEvent.click(button("Full test (60 minutes)"));
    expect((await screen.findByRole("alert")).textContent).toBe(message);
    expect(navigation.push).not.toHaveBeenCalled();
    expect(button("Full test (60 minutes)").disabled).toBe(false);
  });

  it("shows a general message when the API cannot be reached", async () => {
    server.use(http.post(`${api}/attempts`, () => HttpResponse.error()));
    await openTest(academic.id);
    fireEvent.click(button("Practice a passage"));
    expect((await screen.findByRole("alert")).textContent).toBe("We could not start this attempt. Please try again.");
    expect(button("Practice a passage").disabled).toBe(false);
  });

  it("keeps the Listening start screen for a Listening test", async () => {
    await openTest(testFixture.id);
    expect(screen.getByText("Listening test")).toBeTruthy();
    expect(button("Start attempt")).toBeTruthy();
  });
});
