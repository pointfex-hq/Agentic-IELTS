import { randomUUID } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";

import type { components } from "../src/lib/api/schema";

const api = "/api/proxy/api/v1";
const fixtureTitle = "Playwright Reading fixture";

type AttemptState = components["schemas"]["AttemptState"];

test.beforeEach(async ({ page }) => {
  await page.goto("/register");
  await page.getByLabel("Display name").fill("Playwright reader");
  await page.getByLabel("Email").fill("e2e-" + randomUUID() + "@example.com");
  await page.getByLabel("Password").fill(randomUUID());
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/tests$/);
});

/** Through the catalog and its filters to the running exam. Returns the path of the attempt. */
async function startFullTest(page: Page): Promise<string> {
  await page.getByRole("navigation", { name: "Module" }).getByRole("link", { name: "Reading" }).click();
  const examTypes = page.getByRole("navigation", { name: "Exam type" });
  const fixture = page.getByRole("link", { name: "Open test " + fixtureTitle, exact: true });
  await examTypes.getByRole("link", { name: "General Training" }).click();
  await expect(page).toHaveURL(/exam_type=general/);
  await expect(page.getByText("Loading tests…")).toBeHidden();
  await expect(fixture, "an Academic test is not listed under General Training").toBeHidden();
  await examTypes.getByRole("link", { name: "Academic" }).click();
  await expect(fixture, "run make seed-e2e against the database used by the API").toBeVisible();
  await fixture.click();
  await page.getByRole("button", { name: "Full test (60 minutes)" }).click();
  await expect(page).toHaveURL(/\/attempts\/[a-f0-9-]+$/);
  await expect(page.getByRole("heading", { name: "Reading session" })).toBeVisible();
  return new URL(page.url()).pathname;
}

const navigator = (page: Page) => page.getByRole("navigation", { name: "Question navigator" });
const passageButton = (page: Page, number: number) =>
  page.getByRole("navigation", { name: "Passages" }).getByRole("button", { name: "Passage " + number });
const statement = (page: Page, number: number) =>
  page.getByRole("group", { name: new RegExp("^Question " + number + ": ") });
const gap = (page: Page, number: number) =>
  page.getByRole("textbox", { name: new RegExp("^Question " + number + ": ") });
const heading = (page: Page) => page.getByRole("combobox", { name: "1. Paragraph A" });
const bankGap = (page: Page) => page.getByRole("combobox", { name: /^Question 33: / });

async function secondsLeft(page: Page): Promise<number> {
  const text = await page.getByText(/^Time left: \d\d:\d\d$/).innerText();
  const [minutes, seconds] = text.replace("Time left: ", "").split(":").map(Number);
  return minutes * 60 + seconds;
}

/** "Saved" is also on screen before the first save starts, so ask the server what it holds. */
async function expectSaved(page: Page, attempt: string, count: number) {
  await expect.poll(async () => {
    const state: AttemptState = await (await page.request.get(api + attempt)).json();
    return state.answers.length;
  }, { message: "the server holds every answer" }).toBe(count);
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
}

/** The question pane scrolls on its own, so nothing in it may stretch the page below the content. */
async function expectNoEmptySpaceBelow(page: Page) {
  await expect.poll(() => page.evaluate(() => {
    const main = document.getElementById("main-content");
    return document.documentElement.scrollHeight - Math.ceil((main?.getBoundingClientRect().bottom ?? 0) + window.scrollY);
  }), { message: "empty pixels below the page content" }).toBeLessThanOrEqual(1);
}

test("shows readable fallback labels and the right evidence for wrong statements", async ({ page }) => {
  const attempt = await startFullTest(page);
  const cases = [
    { number: 4, choice: "False", correct: "True", quote: "the weather station at a coastal college was moved to a lower roof" },
    { number: 5, choice: "True", correct: "False", quote: "The team put the sensors along the outer edge of each tray" },
    { number: 6, choice: "True", correct: "Not given", quote: "Half the trays sat above ceramic tiles" },
    { number: 7, choice: "Not given", correct: "True", quote: "They logged the temperature with a portable meter" },
  ];
  for (const { number, choice } of cases) {
    await statement(page, number).getByRole("radio", { name: choice, exact: true }).check();
  }
  await expectSaved(page, attempt, cases.length);
  await page.getByRole("button", { name: "Review and submit" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Confirm submit" }).click();
  await page.getByRole("link", { name: "Explanation for question 5", exact: true }).click();

  const evidence = page.getByRole("region", { name: "Passage", exact: true }).locator("mark");
  for (const { number, choice, correct, quote } of cases) {
    const card = page.getByRole("article", { name: new RegExp("^Question " + number + ": ") });
    const tag = [choice, correct].includes("Not given") ? "Not given confusion" : "True/False mix-up";
    await expect(card.getByText(tag, { exact: true })).toBeVisible();
    await expect(card.getByText("Your answer: " + choice, { exact: true })).toBeVisible();
    await expect(card.getByText("Correct answer: " + correct, { exact: true })).toBeVisible();
    const explanation = card.getByText(/^Your answer "/);
    await expect(explanation).toContainText('Your answer "' + choice + '"');
    await expect(explanation).toContainText("The correct answer is " + correct + ".");
    await card.getByRole("button", { name: /^Show/ }).click();
    await expect(evidence).toHaveText(quote);
  }
});

test("takes a full Academic test from the catalog to the feedback", async ({ page }) => {
  await test.step("shows a passage tip before the learner has any Reading history", async () => {
    // The real API has an unseen Reading fixture and runs with the LLM disabled.
    const response = page.waitForResponse((res) => {
      const url = new URL(res.url());
      return url.pathname === api + "/me/recommendations" && url.searchParams.get("module") === "reading";
    });
    await page.goto("/progress?module=reading");
    const recommendations: components["schemas"]["Recommendation"][] = await (await response).json();
    expect(recommendations[0].reason).toBe("least_practiced");
    const tip = "Underline the key words in each question. Look for the same idea in the passage, even when the wording changes.";
    expect(recommendations[0].tip).toBe(tip);
    const practice = page.getByRole("region", { name: "Recommended practice" });
    await expect(practice.getByRole("listitem").first().getByText(tip, { exact: true })).toBeVisible();
    await page.goto("/tests");
  });

  const attempt = await startFullTest(page);
  const startedWith = await secondsLeft(page);
  expect(startedWith).toBeGreaterThan(59 * 60);
  expect(startedWith).toBeLessThanOrEqual(60 * 60);
  await expect(navigator(page).getByRole("button")).toHaveCount(40);
  await expect(navigator(page).getByRole("button", { name: /, unanswered$/ })).toHaveCount(40);

  // Passage 1: matching headings, true/false/not given (question 5 is wrong), sentence completion.
  await expect(page.getByRole("heading", { name: "A small trial on a coastal roof" })).toBeVisible();
  await expectNoEmptySpaceBelow(page);
  await heading(page).selectOption("i");
  await statement(page, 4).getByRole("radio", { name: "True", exact: true }).check();
  await statement(page, 5).getByRole("radio", { name: "True", exact: true }).check();
  await statement(page, 6).getByRole("radio", { name: "Not given", exact: true }).check();
  await gap(page, 10).fill("felt pads");

  // Passage 2: choose two letters, table completion.
  await passageButton(page, 2).click();
  await expect(page.getByRole("heading", { name: "Reusing heat at the Larch Street bakery" })).toBeVisible();
  await page.getByRole("checkbox", { name: /Electricity consumption/ }).check();
  await page.getByRole("checkbox", { name: /Hours the bakery was open/ }).check();
  await gap(page, 19).fill("exhaust duct");

  // Passage 3, through the navigator: summary with a word bank.
  await navigator(page).getByRole("button", { name: "Question 33, unanswered" }).click();
  await expect(page.getByRole("heading", { name: "When has a tidal channel moved?" })).toBeVisible();
  await expect(bankGap(page)).toBeFocused();
  await bankGap(page).selectOption("D");
  await expectSaved(page, attempt, 9);

  await page.reload();
  await expect(navigator(page).getByRole("button", { name: /, answered$/ })).toHaveCount(9);
  expect(await secondsLeft(page), "a reload does not restart the timer").toBeLessThanOrEqual(startedWith);
  await passageButton(page, 1).click();
  await expect(heading(page)).toHaveValue("i");
  await expect(statement(page, 4).getByRole("radio", { name: "True", exact: true })).toBeChecked();
  await expect(statement(page, 5).getByRole("radio", { name: "True", exact: true })).toBeChecked();
  await expect(statement(page, 6).getByRole("radio", { name: "Not given", exact: true })).toBeChecked();
  await expect(gap(page, 10)).toHaveValue("felt pads");
  await passageButton(page, 2).click();
  await expect(page.getByRole("checkbox", { checked: true })).toHaveCount(2);
  await expect(page.getByRole("checkbox", { name: /Electricity consumption/ })).toBeChecked();
  await expect(page.getByRole("checkbox", { name: /Hours the bakery was open/ })).toBeChecked();
  await expect(gap(page, 19)).toHaveValue("exhaust duct");
  await passageButton(page, 3).click();
  await expect(bankGap(page)).toHaveValue("D");

  await page.getByRole("button", { name: "Review and submit" }).click();
  const review = page.getByRole("dialog", { name: "Ready to submit?" });
  await expect(review.getByText(/^31 question\(s\) are unanswered: 2, 3, 7, /)).toBeVisible();
  await review.getByRole("button", { name: "Confirm submit" }).click();

  // Eight correct answers are band 3.5 in the Academic table.
  await expect(page).toHaveURL(new RegExp(attempt + "/result$"));
  await expect(page.getByRole("heading", { name: "Reading results" })).toBeVisible();
  const score = page.getByRole("region", { name: "Score summary" });
  await expect(score.getByText("Raw score", { exact: true })).toBeVisible();
  await expect(score.getByText(/^8\s*\/\s*40$/)).toBeVisible();
  await expect(score.getByText("Estimated band · Academic Reading", { exact: true })).toBeVisible();
  await expect(score.getByText("3.5", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Section scores" }).getByRole("definition"))
    .toHaveText([/^4\s*\/ 13$/, /^3\s*\/ 13$/, /^1\s*\/ 14$/]);

  // The link of the wrong answer opens its card and marks the evidence. No LLM is configured, so the text is the fallback.
  await page.getByRole("link", { name: "Explanation for question 5", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(attempt + "/feedback#question-[a-f0-9-]+$"));
  const passage = page.getByRole("region", { name: "Passage", exact: true });
  const evidence = passage.locator("mark");
  await expect(passage.getByRole("heading", { name: "A small trial on a coastal roof" })).toBeVisible();
  await expect(evidence).toHaveText("The team put the sensors along the outer edge of each tray");
  await expect(evidence).toBeInViewport();
  const wrong = page.getByRole("article", { name: /^Question 5: / });
  await expect(wrong.getByText("Your answer: True", { exact: true })).toBeVisible();
  await expect(wrong.getByText("Correct answer: False", { exact: true })).toBeVisible();
  await expect(wrong.getByText(/^Tip: /)).toBeVisible();

  // Another answer moves the highlight, here to a different passage.
  await page.getByRole("article", { name: /^Question 33: / }).getByRole("button", { name: "Show in the passage" }).click();
  await expect(passage.getByRole("heading", { name: "When has a tidal channel moved?" })).toBeVisible();
  await expect(evidence).toHaveText("the team checks the gauge against a marker on the path");
  await expect(evidence).toBeInViewport();

  // A first Reading submission must be visible from the ordinary Progress link.
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Progress" }).click();
  await expect(page.getByRole("heading", { name: "Your Reading progress" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Attempts over time" })).toBeVisible();
  await page.getByText("View attempt history data table").click();
  await expect(page.getByRole("cell", { name: "8", exact: true })).toBeVisible();

  const modules = page.getByRole("navigation", { name: "Module" });
  await modules.getByRole("link", { name: "Listening" }).click();
  await expect(page.getByRole("heading", { name: "Start your first practice section" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Attempts over time" })).toBeHidden();
  await modules.getByRole("link", { name: "Reading" }).click();
  await expect(page).toHaveURL(/\/progress\?module=reading$/);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Your Reading progress" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Attempts over time" })).toBeVisible();
});

test("keeps the answers after leaving the exam and going back in the browser", async ({ page }) => {
  const attempt = await startFullTest(page);
  await heading(page).selectOption("ii");
  await gap(page, 10).fill("felt pads");
  await expectSaved(page, attempt, 2);

  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Progress" }).click();
  await expect(page).toHaveURL(/\/progress$/);
  await expect(page.getByRole("heading", { name: "Reading session" })).toBeHidden();
  await page.goBack();
  await expect(heading(page)).toHaveValue("ii");
  await expect(gap(page, 10)).toHaveValue("felt pads");

  // The session that came back still saves.
  await gap(page, 13).fill("spring");
  await expectSaved(page, attempt, 3);
});
