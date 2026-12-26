import { defineConfig, devices } from "@playwright/test";

import base from "./playwright.config";

/**
 * J1 : lecture hors ligne. Contre `vite build` + `vite preview` (le worker n'existe pas sur `vite dev`), avec une
 * API simulée : ni serveur, ni base de données, ni réseau nécessaires. Port propre pour ne jamais tester un ancien build.
 */
export default defineConfig({
  testDir: "./e2e/offline",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 45_000,
  expect: { timeout: 10_000 },
  reporter: [["list"]],
  webServer: { command: "npm run preview -- --port 4175", url: "http://127.0.0.1:4175", reuseExistingServer: false },
  use: { ...base.use, baseURL: "http://127.0.0.1:4175", serviceWorkers: "allow" },
  projects: [{ name: "j1", use: { ...devices["Desktop Chrome"] } }],
});
