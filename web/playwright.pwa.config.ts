import { defineConfig, devices } from "@playwright/test";

import base from "./playwright.config";

/** Parcours PWA et mobile, contre `vite build` + `vite preview` : le worker n'existe pas sur `vite dev`. */
export default defineConfig({
  ...base,
  testDir: "./e2e/pwa",
  testIgnore: [],
  reporter: [["list"]],
  webServer: { command: "npm run preview", url: "http://127.0.0.1:4173", reuseExistingServer: true },
  use: { ...base.use, baseURL: "http://127.0.0.1:4173", serviceWorkers: "allow" },
  projects: [
    { name: "pwa", testMatch: "pwa.spec.ts", use: { ...devices["Desktop Chrome"] } },
    {
      name: "mobile",
      testMatch: "mobile.spec.ts",
      use: { ...devices["Pixel 7"], viewport: { width: 390, height: 844 }, serviceWorkers: "block" },
    },
  ],
});
