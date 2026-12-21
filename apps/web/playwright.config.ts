import { defineConfig } from "@playwright/test";

const localUrl = "http://localhost:3000";
const externalUrl = process.env.E2E_BASE_URL;

export default defineConfig({
  testDir: "./e2e",
  // Keep browser tests out of Vitest's *.test.* and *.spec.* discovery.
  testMatch: "**/*.pw.ts",
  outputDir: "../../var/playwright",
  reporter: "list",
  forbidOnly: Boolean(process.env.CI),
  workers: 1,
  timeout: 60_000,
  globalTimeout: 240_000,
  use: {
    baseURL: externalUrl ?? localUrl,
    browserName: "chromium",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
  webServer: externalUrl ? undefined : {
    command: "pnpm start --hostname localhost",
    url: localUrl,
    reuseExistingServer: !process.env.CI,
  },
});
