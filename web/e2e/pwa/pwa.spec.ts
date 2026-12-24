import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { chromium, expect, test, type Page } from "@playwright/test";

import { expectHome, fr, signIn, signOutViaMenu } from "../support";

async function waitForWorker(page: Page): Promise<void> {
  await page.evaluate(async () => {
    await navigator.serviceWorker.ready;
  });
  await expect.poll(() => page.evaluate(() => navigator.serviceWorker.controller !== null)).toBe(true);
}

test("installable : manifeste, icônes, worker actif, aucune erreur CDP", async ({ baseURL, launchOptions }) => {
  // Profil persistant : un contexte de navigation privée n'est jamais installable.
  const profile = mkdtempSync(join(tmpdir(), "vorpal-pwa-"));
  const context = await chromium.launchPersistentContext(profile, { ...launchOptions, baseURL: baseURL ?? "" });
  try {
    const page = await context.newPage();
    await page.goto("/connexion");
    await waitForWorker(page);
    for (const [path, size] of [["icon-192", 192], ["icon-512", 512], ["maskable-512", 512], ["apple-touch-icon", 180]] as const) {
      const width = await page.evaluate(async (src) => {
        const image = new Image();
        image.src = src;
        await image.decode();
        return image.naturalWidth;
      }, `/icons/${path}.png`);
      expect(width).toBe(size);
    }
    const session = await context.newCDPSession(page);
    const manifest = await session.send("Page.getAppManifest");
    expect(manifest.errors).toEqual([]);
    const { installabilityErrors } = await session.send("Page.getInstallabilityErrors");
    expect(installabilityErrors).toEqual([]);
  } finally {
    await context.close();
    rmSync(profile, { recursive: true, force: true });
  }
});

test("hors ligne : la coque démarre avec le bandeau, puis reprend au retour du réseau", async ({ page, context }) => {
  await page.goto("/connexion");
  await waitForWorker(page);
  await context.setOffline(true);
  await page.reload();
  await expect(page.getByText(fr.pwa.offline)).toBeVisible();
  await expect(page.getByText(fr.auth.session.failed)).toBeVisible();
  await context.setOffline(false);
  await expect(page.getByText(fr.pwa.offline)).toHaveCount(0);
  await expect(page.getByLabel(fr.auth.login.identifier)).toBeVisible();
});

test("confidentialité : aucune adresse du serveur dans le cache après une session", async ({ page }) => {
  await page.goto("/connexion");
  await waitForWorker(page);
  await signIn(page, "ventes-j1");
  await expectHome(page);
  for (const screen of ["customers", "invoices", "payments"] as const) {
    await page.getByRole("link", { name: fr.ventes[screen].title, exact: true }).click();
    await expect(page.getByRole("heading", { name: fr.ventes[screen].listTitle })).toBeVisible();
  }
  await signOutViaMenu(page);
  await expect(page.getByLabel(fr.auth.login.identifier)).toBeVisible();
  const paths = await page.evaluate(async () => {
    const found: string[] = [];
    for (const name of await caches.keys()) {
      for (const request of await (await caches.open(name)).keys()) {
        found.push(new URL(request.url).pathname);
      }
    }
    return found;
  });
  expect(paths).toContain("/index.html");
  expect(paths.filter((path) => /^\/(api|healthz|readyz)/.test(path))).toEqual([]);
});
