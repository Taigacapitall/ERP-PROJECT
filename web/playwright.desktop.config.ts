import { defineConfig, devices } from "@playwright/test";

import base from "./playwright.config";

/**
 * J4 : l'interface du BUREAU (`build:desktop`) dans Chromium, avec un pont Tauri et une API simulés. Ceci ne
 * teste PAS la fenêtre native (WebKitGTK ou WebView2).
 */
export default defineConfig({
  testDir: "./e2e/desktop",
  workers: 1,
  timeout: 45_000,
  expect: { timeout: 10_000 },
  reporter: [["list"]],
  webServer: { command: "npm run preview -- --port 4176 --outDir dist-desktop", url: "http://127.0.0.1:4176", reuseExistingServer: false },
  use: { ...base.use, baseURL: "http://127.0.0.1:4176" },
  projects: [{ name: "desktop", use: { ...devices["Desktop Chrome"] } }],
});
