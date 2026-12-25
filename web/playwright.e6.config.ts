import { defineConfig, devices } from "@playwright/test";

/** Parcours E6 : serveur de développement (la page /design n'existe que là) et API simulée. */
export default defineConfig({
  testDir: "./e2e/design",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  outputDir: "test-results/e6",
  snapshotPathTemplate: "{testDir}/__captures__/{arg}{ext}",
  expect: { timeout: 10_000, toHaveScreenshot: { animations: "disabled", caret: "hide" } },
  webServer: {
    command: "node node_modules/vite/bin/vite.js",
    env: { VORPAL_WEB_PORT: "5175" },
    url: "http://127.0.0.1:5175",
    reuseExistingServer: false,
  },
  use: {
    baseURL: "http://127.0.0.1:5175",
    locale: "fr-FR",
    timezoneId: "Africa/Lubumbashi",
    serviceWorkers: "block",
  },
  projects: [{ name: "e6", use: { ...devices["Desktop Chrome"] } }],
});
