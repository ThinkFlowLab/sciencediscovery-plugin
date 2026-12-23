import { defineConfig, devices } from "@playwright/test";

const outputDir = process.env.E2E_OUTPUT_DIR || "test-results";

export default defineConfig({
  testDir: "./specs",
  testMatch: "**/*.spec.ts",
  timeout: 240_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: Boolean(process.env.CI),
  outputDir,
  reporter: [
    ["list"],
    ["json", { outputFile: `${outputDir}/results.json` }],
    ["html", { open: "never", outputFolder: process.env.E2E_HTML_REPORT || "playwright-report" }],
  ],
  use: {
    baseURL: process.env.WS_BASE_URL || "http://localhost:5173",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
    launchOptions: {
      args: ["--no-sandbox"],
    },
  },
  projects: [
    {
      name: "real",
      grep: /@real/,
      grepInvert: /@status:(partial|restricted)/,
      use: { ...devices["Desktop Chrome"] },
    },
    {
      name: "partial",
      grep: /@status:partial/,
      use: { ...devices["Desktop Chrome"] },
    },
    {
      name: "restricted",
      grep: /@status:restricted/,
      use: { ...devices["Desktop Chrome"] },
    },
  ],
});
