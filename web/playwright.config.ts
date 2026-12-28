import { defineConfig, devices } from "@playwright/test";

/**
 * Parcours navigateur → serveur web → API réelle → PostgreSQL. Se lance par `verify_e2.sh` (base, migrations,
 * données, API et serveur web démarrés puis arrêtés proprement). Un seul processus : les comptes de développement
 * sont partagés et la limitation de tentatives est par adresse.
 */
export default defineConfig({
  testDir: "./e2e",
  testIgnore: ["pwa/**", "design/**", "offline/**", "desktop/**"], // E5 : voir playwright.pwa.config.ts ; J1 : playwright.j1.config.ts
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 45_000,
  expect: { timeout: 10_000 },
  reporter: [["list"], ["html", { open: "never", outputFolder: "e2e-report" }]],
  globalSetup: "./e2e/global-setup.ts",
  use: {
    baseURL: process.env.VORPAL_E2E_BASE_URL ?? "http://127.0.0.1:5174",
    locale: "fr-FR",
    serviceWorkers: "block",
    timezoneId: "Africa/Lubumbashi",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    // Navigateur imposé (environnements sans accès au téléchargement de Playwright) ; sinon celui de Playwright.
    // VORPAL_E2E_CHROMIUM_ARGS : options de lancement supplémentaires, séparées par des espaces (environnements restreints).
    launchOptions: process.env.VORPAL_E2E_CHROMIUM
      ? {
          executablePath: process.env.VORPAL_E2E_CHROMIUM,
          args: (process.env.VORPAL_E2E_CHROMIUM_ARGS ?? "").split(" ").filter((arg) => arg !== ""),
        }
      : {},
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
