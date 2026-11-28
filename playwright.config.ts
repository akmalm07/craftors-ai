import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  timeout: 95000,
  expect: {timeout: 35000},
  outputDir: "output/playwright/results",
  reporter: "list",
  use: {
    baseURL: process.env.CRAFTORS_E2E_URL || "http://localhost:3000",
    ...devices["Desktop Chrome"],
    viewport: {width:1440,height:900},
    acceptDownloads: true,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    launchOptions: {args:["--enable-unsafe-swiftshader"]},
  },
});
