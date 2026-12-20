import { randomUUID } from "node:crypto";
import { expect, test, type Locator, type Page, type Response } from "@playwright/test";

import type { components } from "../src/lib/api/schema";

const api = "/api/proxy/api/v1";
const fixtureTitle = "Playwright Listening fixture";

type AttemptState = components["schemas"]["AttemptState"];
test.beforeEach(async ({ page }) => {
  await page.goto("/register");
  await page.getByLabel("Display name").fill("Playwright learner");
  await page.getByLabel("Email").fill("e2e-" + randomUUID() + "@example.com");
  await page.getByLabel("Password").fill(randomUUID());
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/tests$/);
});

async function startAttempt(page: Page, mode: "Exam" | "Practice"): Promise<string> {
  const fixture = page.getByRole("link", { name: "Open test " + fixtureTitle, exact: true });
  await expect(fixture, "run make seed-e2e against the database used by the API").toBeVisible();
  await fixture.click();
  await page.getByRole("radio", { name: new RegExp("^" + mode) }).check();
  await page.getByRole("button", { name: "Start attempt" }).click();
  await expect(page).toHaveURL(/\/attempts\/[a-f0-9-]+$/);
  await expect(page.getByRole("heading", { name: "Section 1", exact: true })).toBeVisible();
  return new URL(page.url()).pathname;
}

function answerInput(page: Page, number: number): Locator {
  return page.getByRole("textbox", { name: "Question " + number + ": Fixture answer " + number });
}

function saveResponse(page: Page, attempt: string): Promise<Response> {
  return page.waitForResponse((response) =>
    new URL(response.url()).pathname === api + attempt + "/answers"
    && response.request().method() === "PUT",
  );
}

async function answerAndSave(page: Page, attempt: string, number: number, answer: string) {
  const saved = saveResponse(page, attempt);
  await answerInput(page, number).fill(answer);
  expect((await saved).ok(), "autosave accepted the answer").toBe(true);
  await expect(page.getByText("All answers saved", { exact: true })).toBeVisible();
}

async function startExamAudio(page: Page, attempt: string, section: number) {
  const granted = page.waitForResponse((response) =>
    new URL(response.url()).pathname === api + attempt + "/sections/" + section + "/audio"
    && response.request().method() === "GET",
  );
  await page.getByRole("button", { name: "Start section" }).click();
  expect((await granted).ok(), "exam audio request succeeds in section " + section).toBe(true);
}

async function waitForAudioToFinish(page: Page) {
  // Allow real playback of the five-second fixture plus browser scheduling time.
  await expect(page.getByText("Audio finished", { exact: true })).toBeVisible({ timeout: 12_000 });
}

test("answers and submits a four-section exam with the expected raw score", async ({ page }) => {
  const attempt = await startAttempt(page, "Exam");
  const sections = page.getByRole("navigation", { name: "Sections" });
  for (const [number, value] of [[1, "Monday"], [2, "bridge"], [3, "museum"], [4, "river"]] as const) {
    if (number > 1) await sections.getByRole("button", { name: "Section " + number, exact: true }).click();
    await expect(page.getByRole("heading", { name: "Section " + number, exact: true })).toBeVisible();
    await startExamAudio(page, attempt, number);
    await answerAndSave(page, attempt, number, value);
    await waitForAudioToFinish(page);
  }

  await page.getByRole("button", { name: "Review and submit" }).click();
  const review = page.getByRole("dialog", { name: "Ready to submit?" });
  await expect(review.getByText("All questions have an answer.")).toBeVisible();
  await review.getByRole("button", { name: "Confirm submit" }).click();
  await expect(page).toHaveURL(/\/attempts\/[a-f0-9-]+\/result$/);
  const score = page.getByRole("region", { name: "Score summary" });
  await expect(score.getByText("Raw score", { exact: true })).toBeVisible();
  await expect(score.getByText(/^3\s*\/\s*4$/)).toBeVisible();
});

test("pauses and replays the real practice audio", async ({ page }) => {
  await startAttempt(page, "Practice");
  const play = page.getByRole("button", { name: "Play audio", exact: true });
  const pause = page.getByRole("button", { name: "Pause audio", exact: true });
  const media = page.waitForResponse((response) => response.request().resourceType() === "media");
  await play.click();
  expect((await media).status(), "the signed audio is served on the web origin").toBeLessThan(400);
  await expect(pause).toBeVisible();
  await pause.click();
  await expect(page.locator("audio")).toHaveJSProperty("paused", true);
  await play.click();
  await waitForAudioToFinish(page);
  await play.click();
  await expect(pause).toBeVisible();
  await expect(page.locator("audio")).toHaveJSProperty("ended", false);
});

test("rejects a second exam audio request", async ({ page }) => {
  const attempt = await startAttempt(page, "Exam");
  await startExamAudio(page, attempt, 1);
  const second = await page.request.get(api + attempt + "/sections/1/audio");
  expect(second.status()).toBe(403);
  expect(await second.json()).toMatchObject({ error: { code: "audio_already_played" } });
});

test("restores a saved answer after reloading the practice attempt", async ({ page }) => {
  const attempt = await startAttempt(page, "Practice");
  await answerAndSave(page, attempt, 1, "Monday");
  await page.reload();
  await expect(answerInput(page, 1)).toHaveValue("Monday");
});

test("saves an offline edit once the browser comes back online", async ({ page, context }) => {
  const attempt = await startAttempt(page, "Practice");
  await context.setOffline(true);
  let saved: Promise<Response>;
  try {
    const failed = page.waitForEvent("requestfailed", (request) =>
      new URL(request.url()).pathname === api + attempt + "/answers" && request.method() === "PUT",
    );
    await answerInput(page, 1).fill("Monday");
    await failed;
    await expect(page.getByText(/^Offline\. Your answers are kept on this page/)).toBeVisible();
    saved = saveResponse(page, attempt);
  } finally {
    await context.setOffline(false);
  }
  expect((await saved).ok(), "autosave retries after reconnecting").toBe(true);
  await expect(page.getByText("All answers saved", { exact: true })).toBeVisible();
  await page.reload();
  await expect(answerInput(page, 1)).toHaveValue("Monday");
});

test("keeps saving after the access cookie expires mid-attempt", async ({ page, context }) => {
  const attempt = await startAttempt(page, "Practice");
  await answerAndSave(page, attempt, 1, "Monday");
  // The browser drops the access cookie after 60 minutes; the 7-day refresh cookie stays.
  await context.clearCookies({ name: "agentic_ielts_access" });
  const refused = page.waitForResponse((response) =>
    new URL(response.url()).pathname === api + attempt + "/answers" && response.status() === 401,
  );
  await answerInput(page, 1).fill("Tuesday");
  await refused;
  await expect(page.getByText("All answers saved", { exact: true })).toBeVisible();
  await page.reload();
  await expect(answerInput(page, 1)).toHaveValue("Tuesday");
});

test("rejects an invalid answer and still accepts a valid edit", async ({ page }) => {
  const attempt = await startAttempt(page, "Practice");
  const response = await page.request.get(api + attempt);
  expect(response.ok()).toBe(true);
  const state: AttemptState = await response.json();
  const question = state.sections[0].groups[0].questions[0];

  const rejected = await page.request.put(api + attempt + "/answers", {
    data: { answers: [{ question_id: question.id, response: { choice: "A" } }] },
  });
  expect(rejected.status()).toBe(422);
  expect(await rejected.json()).toMatchObject({ error: { code: "invalid_answer_payload" } });

  await answerAndSave(page, attempt, 1, "Monday");
  await page.reload();
  await expect(answerInput(page, 1)).toHaveValue("Monday");
});
