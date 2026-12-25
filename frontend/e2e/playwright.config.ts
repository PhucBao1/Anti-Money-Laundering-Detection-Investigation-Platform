import { defineConfig } from "@playwright/test";

/** Runs against `make up-core`. The tests share one queue, so they run one after another. */
export default defineConfig({
  testDir: "tests",
  workers: 1,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: [["list"]],
  use: {
    baseURL: `http://localhost:${process.env.CONSOLE_PORT ?? "3100"}`,
    locale: "vi-VN",
    viewport: { width: 1280, height: 860 },
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
});
