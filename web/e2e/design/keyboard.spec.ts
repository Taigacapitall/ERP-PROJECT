import { expect, test, type Locator, type Page } from "@playwright/test";

import { fr } from "../../src/i18n/locales/fr";

import { mockApi, settled } from "./mock";

/** Atteint la cible à la seule touche Tab. */
async function tabTo(page: Page, target: Locator): Promise<void> {
  for (let step = 0; step < 60; step += 1) {
    if (await target.evaluate((element) => element === document.activeElement)) {
      return;
    }
    await page.keyboard.press("Tab");
  }
  await expect(target).toBeFocused();
}

test("clavier : connexion", async ({ page }) => {
  await mockApi(page, false);
  await page.goto("/connexion");
  await tabTo(page, page.getByLabel(fr.auth.login.identifier));
  await tabTo(page, page.getByLabel(fr.auth.login.password, { exact: true }));
  await tabTo(page, page.getByRole("button", { name: fr.auth.login.submit }));
});

test("clavier : navigation, liste, modale et retour du focus", async ({ page }) => {
  await mockApi(page);
  await page.goto("/");
  await settled(page);
  await tabTo(page, page.getByRole("link", { name: fr.ventes.invoices.title, exact: true }));
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 2, name: fr.ventes.invoices.listTitle })).toBeVisible();
  await settled(page);
  const open = page.getByRole("button", { name: fr.ventes.invoiceForm.open });
  await tabTo(page, open);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(open).toBeFocused();
});

test("fenêtre étroite et mouvement réduit", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 390, height: 844 });
  await mockApi(page);
  await page.goto("/design");
  await settled(page);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  const duration = await page.getByRole("switch").first().evaluate((element) => getComputedStyle(element).transitionDuration);
  expect(duration).toBe("0s");
});
