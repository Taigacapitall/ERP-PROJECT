import { expect, test, type Page } from "@playwright/test";

import { en } from "../../src/i18n/locales/en";
import { fr } from "../../src/i18n/locales/fr";

import { mockApi, settled } from "./mock";

async function gallery(page: Page): Promise<void> {
  await mockApi(page);
  await page.goto("/design");
  await expect(page.getByRole("heading", { level: 1, name: fr.demo.title })).toBeVisible();
  await settled(page);
}

test.describe("captures de référence", () => {
  test("design en français et en anglais", async ({ page }) => {
    await gallery(page);
    await expect(page).toHaveScreenshot("design-fr.png", { fullPage: true });
    await page.getByRole("button", { name: en.language.en }).click();
    await settled(page);
    await expect(page).toHaveScreenshot("design-en.png", { fullPage: true });
  });
});

test("une capture volontairement fausse fait échouer la comparaison", async ({ page }) => {
  await gallery(page);
  await page.getByRole("switch").first().click();
  await page.getByRole("heading", { level: 1 }).evaluate((element) => {
    element.remove();
  });
  await expect(expect(page).toHaveScreenshot("design-fr.png", { fullPage: true, timeout: 5_000 })).rejects.toThrow();
});
