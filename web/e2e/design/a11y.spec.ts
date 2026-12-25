import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { en } from "../../src/i18n/locales/en";
import { fr } from "../../src/i18n/locales/fr";

import { mockApi, settled } from "./mock";

test.beforeEach(async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" }); // pas de mesure au milieu d'une transition
});

/** Bloquant : violations `serious` ou `critical` (WCAG 2.1 AA). Les autres sont écrites dans la sortie. */
async function check(page: Page, name: string): Promise<void> {
  await settled(page);
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).exclude(".titre-geant").analyze();
  const describe = violations.map((v) => `${name} [${v.impact ?? "?"}] ${v.id} : ${v.nodes.map((n) => n.target.join(" ")).join(" | ")}`);
  if (describe.length > 0) {
    console.log(describe.join("\n"));
  }
  expect(violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id)).toEqual([]);
}

test("axe : connexion", async ({ page }) => {
  await mockApi(page, false);
  await page.goto("/connexion");
  await expect(page.getByLabel(fr.auth.login.identifier)).toBeVisible();
  await check(page, "connexion");
});

test("axe : /design en français et en anglais, modale comprise", async ({ page }) => {
  await mockApi(page);
  await page.goto("/design");
  await check(page, "design-fr");
  await page.getByRole("button", { name: fr.ds.modal.open }).click();
  await check(page, "modale");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: en.language.en }).click();
  await check(page, "design-en");
});

for (const [name, path] of [
  ["coquille", "/"],
  ["clients", "/ventes/clients"],
  ["factures", "/ventes/factures"],
  ["paiements", "/ventes/paiements"],
  ["impayes", "/ventes/impayes"],
] as const) {
  test(`axe : ${name}`, async ({ page }) => {
    await mockApi(page);
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await check(page, name);
  });
}

test("axe : détail et formulaire de facture", async ({ page }) => {
  await mockApi(page);
  await page.goto("/ventes/factures");
  await settled(page);
  await page.getByRole("row").filter({ hasText: "Alpha SARL" }).getByRole("button").click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await check(page, "detail");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: fr.ventes.invoiceForm.open }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await check(page, "formulaire");
});
