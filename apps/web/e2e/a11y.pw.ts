import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import type { AxeResults } from "axe-core";
import { expect, test, type Page } from "@playwright/test";

import {
  attemptId, feedback, newExam, practiceAttempt, progress, recommendations, result, runningExam, testDetail, testId, tests, transcript,
} from "./a11y-fixtures";

// The API is mocked, so every question type and a full result are on screen without a database.
const widths = [360, 768, 1280];
const axeSource = readFileSync(createRequire(import.meta.url).resolve("axe-core/axe.min.js"), "utf8");
const map = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300"><rect width="400" height="300" fill="#e2e8f0"/></svg>`;

async function mockApi(page: Page, attempt = practiceAttempt) {
  const attemptPath = `/attempts/${attemptId}`;
  const replies: Record<string, unknown> = {
    "/tests": tests, [`/tests/${testId}`]: testDetail, "/me/progress": progress, "/me/recommendations": recommendations,
    [attemptPath]: attempt, [`${attemptPath}/result`]: result, [`${attemptPath}/feedback`]: feedback,
    [`${attemptPath}/sections/1/transcript`]: transcript,
  };
  await page.route("**/api/proxy/api/v1/**", (route) => {
    const reply = replies[new URL(route.request().url()).pathname.replace("/api/proxy/api/v1", "")];
    return route.fulfill(reply && route.request().method() === "GET" ? { json: reply } : { status: 404, json: { error: { code: "not_found", message: "Not mocked" } } });
  });
  await page.route("**/assets/**", (route) => route.fulfill({ contentType: "image/svg+xml", body: map }));
}

test.beforeEach(async ({ context, baseURL }) => {
  await context.addCookies([{ name: "agentic_ielts_access", value: "mocked", url: baseURL }]);
});

/** Every problem axe, the page width and the tap targets show, as readable lines. */
async function problems(page: Page): Promise<string[]> {
  await page.evaluate(axeSource);
  return page.evaluate(async () => {
    const { axe } = window as unknown as { axe: { run: () => Promise<AxeResults> } };
    const found = (await axe.run()).violations.flatMap(({ id, impact, nodes }) =>
      nodes.map(({ html }) => `${impact} ${id}: ${html.slice(0, 160)}`));

    const root = document.documentElement;
    if (root.scrollWidth > root.clientWidth) found.push(`page is ${root.scrollWidth} px wide in a ${root.clientWidth} px window`);

    const modal = document.querySelector("dialog:modal");
    for (const element of (modal ?? document).querySelectorAll<HTMLElement>("a, button, input, select, summary")) {
      if (!element.checkVisibility() || element.matches(".sr-only")) continue; // the skip link, hidden until it has focus
      const target = element.closest("label") ?? element; // a label is part of the target of its input
      const { width, height } = target.getBoundingClientRect();
      const inSentence = element.matches("a") && element.parentElement?.matches("p") && element.parentElement.textContent !== element.textContent;
      if ((width < 44 || height < 44) && !inSentence) found.push(`${Math.round(width)}x${Math.round(height)} px target: ${element.outerHTML.slice(0, 160)}`);
    }
    return found;
  });
}

type Screen = { name: string; path: string; attempt?: typeof practiceAttempt; ready: (page: Page) => Promise<unknown> };
const heading = (name: string | RegExp) => (page: Page) => expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
const openSection = (number: number) => async (page: Page) => {
  await page.getByRole("button", { name: `Section ${number}`, exact: true }).click();
  await heading(`Section ${number}`)(page);
};
const session = `/attempts/${attemptId}`;
const screens: Screen[] = [
  { name: "login", path: "/login", ready: heading("Welcome back") },
  { name: "register", path: "/register", ready: heading(/./) },
  { name: "tests list", path: "/tests", ready: (page) => expect(page.getByRole("heading", { name: tests[0].title })).toBeVisible() },
  { name: "start test", path: `/tests/${testId}`, ready: heading(tests[0].title) },
  { name: "session with a form and a table", path: session, ready: heading("Section 1") },
  { name: "session with choices", path: session, ready: openSection(2) },
  { name: "session with a map and a flow chart", path: session, ready: openSection(3) },
  { name: "exam before the audio", path: session, attempt: newExam, ready: heading("Section 1") },
  { name: "exam with a running timer", path: session, attempt: runningExam(200), ready: (page) => expect(page.getByText(/Section 1: 0/)).toBeVisible() },
  {
    name: "submit dialog", path: session, ready: async (page) => {
      await page.getByRole("button", { name: "Review and submit" }).click();
      await expect(page.getByRole("dialog", { name: "Ready to submit?" })).toBeVisible();
    },
  },
  { name: "result", path: `${session}/result`, ready: heading("Listening results") },
  {
    name: "feedback", path: `${session}/feedback`, ready: async (page) => {
      await page.getByRole("button", { name: "Listen to the evidence" }).first().click();
      await expect(page.getByRole("heading", { name: "Transcript" })).toBeVisible();
    },
  },
  {
    name: "progress", path: "/progress", ready: async (page) => {
      await heading("Your Listening progress")(page);
      for (const table of await page.getByText(/^View .* data table$/).all()) await table.click();
    },
  },
];

for (const { name, path, attempt, ready } of screens) {
  test(`${name}: no axe violations, sideways scrolling or small targets`, async ({ page }) => {
    await mockApi(page, attempt);
    for (const width of widths) {
      await page.setViewportSize({ width, height: 800 });
      await page.goto(path);
      await ready(page);
      expect(await problems(page), `at ${width} px`).toEqual([]);
    }
  });
}

test("every page has its own title", async ({ page }) => {
  await mockApi(page);
  const titles = {
    "/login": "Sign in", "/register": "Create an account", "/tests": "Listening tests", [`/tests/${testId}`]: "Start a test",
    [session]: "Test session", [`${session}/result`]: "Results", [`${session}/feedback`]: "Feedback", "/progress": "Progress",
  };
  for (const [path, title] of Object.entries(titles)) {
    await page.goto(path);
    await expect(page).toHaveTitle(`${title} | Agentic IELTS`);
  }
});

test("the skip link is the first stop and leads to the page content", async ({ page }) => {
  await mockApi(page);
  await page.goto("/tests");
  await expect(page.getByRole("heading", { name: tests[0].title })).toBeVisible();
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Skip to main content" });
  await expect(skip).toBeFocused();
  expect((await skip.boundingBox())?.height).toBeGreaterThanOrEqual(44);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("main")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Listening", exact: true })).toBeFocused(); // the module switch
});

test("every stop in a practice session shows a focus outline, and no stop is a trap", async ({ page }) => {
  await mockApi(page);
  await page.goto(session);
  await heading("Section 1")(page);
  const stops: string[] = [];
  for (let index = 0; index < 60; index += 1) {
    await page.keyboard.press("Tab");
    const stop = await page.evaluate(() => {
      const element = document.activeElement;
      if (!element || element === document.body) return null;
      const { outlineStyle, outlineWidth } = getComputedStyle(element);
      return { name: element.outerHTML.slice(0, 160), outlined: outlineStyle !== "none" && parseFloat(outlineWidth) >= 2 };
    });
    if (!stop) break; // past the last control
    expect(stop.outlined, stop.name).toBe(true);
    stops.push(stop.name);
  }
  expect(new Set(stops).size).toBe(stops.length);
  expect(stops.at(-1)).toContain("bg-brand px-5"); // Review and submit
});

test("the submit dialog keeps the focus and gives it back", async ({ page }) => {
  await mockApi(page);
  await page.goto(session);
  const open = page.getByRole("button", { name: "Review and submit" });
  await open.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "Ready to submit?" });
  await expect(dialog.getByRole("heading")).toBeFocused(); // a second Enter must not submit
  for (let index = 0; index < 5; index += 1) {
    await page.keyboard.press("Tab");
    expect(await page.evaluate(() => document.activeElement === document.body || Boolean(document.activeElement?.closest("dialog")))).toBe(true);
  }
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(open).toBeFocused();

  // The submit request is not mocked, so it fails: the message has to be inside the dialog.
  await page.keyboard.press("Enter");
  await dialog.getByRole("button", { name: "Confirm submit" }).click();
  await expect(dialog.getByRole("alert")).toContainText("could not submit");
});

test("an open dialog does not block the result page when the attempt ends elsewhere", async ({ page }) => {
  await mockApi(page);
  await page.route("**/api/proxy/api/v1/attempts/*/answers", async (route) => {
    await expect(page.getByRole("dialog")).toBeVisible();
    await route.fulfill({ status: 409, json: { error: { code: "attempt_already_submitted", message: "Submitted in another tab" } } });
  });
  await page.goto(session);
  await page.getByRole("textbox").first().fill("Monday");
  await page.getByRole("button", { name: "Review and submit" }).click();
  await heading("Listening results")(page);
  await page.getByRole("link", { name: "See explanations" }).click();
  await heading("Feedback")(page);
});

test("the exam timer stays on screen and speaks at milestones only", async ({ page }) => {
  await page.clock.install();
  await mockApi(page, runningExam(90));
  await page.setViewportSize({ width: 360, height: 640 });
  await page.goto(session);
  const spoken = page.locator("[aria-live]", { hasText: "Section 1: less than" });
  await expect(spoken).toHaveText("Section 1: less than 5 minutes left");
  await page.getByRole("button", { name: "Review and submit" }).scrollIntoViewIfNeeded();
  await expect(page.getByText(/^Time: Section 1: 0/)).toBeInViewport();
  await page.clock.fastForward(40_000);
  await expect(spoken).toHaveText("Section 1: less than 1 minute left");
});

test("player shortcuts leave the browser's own keys alone", async ({ page }) => {
  await mockApi(page);
  await page.goto(session);
  await heading("Section 1")(page);
  const taken = (init: { key: string; altKey?: boolean }, selector = "main") => page.locator(selector).first().evaluate(
    (element, options) => !element.dispatchEvent(new KeyboardEvent("keydown", { ...options, bubbles: true, cancelable: true })), init,
  );
  expect(await taken({ key: "ArrowLeft" })).toBe(true); // 10 seconds back
  expect(await taken({ key: "ArrowLeft", altKey: true })).toBe(false); // previous page
  expect(await taken({ key: "ArrowRight" }, "[role=region][tabindex='0']")).toBe(false); // scrolls the table
});

test("the transcript takes the focus, and the way back returns it", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await mockApi(page);
  await page.goto(`${session}/feedback`);
  const listen = page.getByRole("button", { name: "Listen to the evidence" }).first();
  await listen.click();
  await expect(page.getByRole("complementary", { name: "Transcript" })).toBeFocused();
  await expect(page.locator("mark")).toBeInViewport();
  await page.getByRole("button", { name: "Back to the answer" }).click();
  await expect(listen).toBeFocused();
  expect(await page.getByText("Preparing your explanations…").evaluate((element) => getComputedStyle(element).animationIterationCount)).toBe("1");
});
