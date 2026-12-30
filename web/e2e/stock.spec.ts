// I2 : mouvement puis inventaire, navigateur → API réelle → PostgreSQL.
import { expect, test } from "@playwright/test";

import { fr } from "../src/i18n/locales/fr";

import { expectHome, signIn } from "./support";

test("entrée, sortie refusée, alerte puis inventaire", async ({ page }) => {
  const suffix = String(Date.now()).slice(-7);
  const item = `ART-${suffix}`;
  const warehouse = `DEP-${suffix}`;
  const stock = fr.stock;
  await signIn(page, "stock-parcours");
  await expectHome(page);
  const navigation = page.getByRole("navigation", { name: fr.shell.nav.label });

  await navigation.locator('a[href="/stock/articles"]').click();
  await page.getByLabel(stock.warehouses.code).fill(warehouse);
  await page.getByLabel(stock.warehouses.name).fill("Dépôt d’essai");
  await page.getByRole("button", { name: stock.warehouses.add }).click();
  await expect(page.getByRole("cell", { name: warehouse, exact: true })).toBeVisible();
  await page.getByRole("button", { name: stock.items.new }).click();
  const form = page.getByRole("dialog");
  await form.getByLabel(stock.code, { exact: true }).fill(item);
  await form.getByLabel(stock.name, { exact: true }).fill("Ciment");
  await form.getByLabel(stock.threshold).fill("5");
  await form.getByRole("button", { name: stock.save }).click();
  await expect(form).toHaveCount(0);

  const record = async (kind: string, quantity: string) => {
    await page.getByRole("button", { name: stock.movements.new }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel(stock.type).selectOption(kind);
    await dialog.getByLabel(stock.item, { exact: true }).selectOption(item);
    await dialog.getByLabel(stock.warehouse, { exact: true }).selectOption(warehouse);
    await dialog.getByLabel(stock.quantity, { exact: true }).fill(quantity);
    if (kind === "receipt") await dialog.getByLabel(stock.unitCost).fill("2,5");
    await dialog.getByRole("button", { name: stock.movements.record }).press("Enter"); // clavier
    return dialog;
  };
  await navigation.locator('a[href="/stock/mouvements"]').click();
  await expect(await record("receipt", "10")).toHaveCount(0);
  const refused = await record("issue", "11");
  await expect(refused.getByRole("alert")).toHaveText(fr.errors.codes.insufficient_stock);
  await page.keyboard.press("Escape");
  await expect(await record("issue", "6")).toHaveCount(0);

  await navigation.locator('a[href="/stock/alertes"]').click();
  await expect(page.getByRole("table", { name: stock.alerts.heading }).getByRole("row").filter({ hasText: item })).toBeVisible();

  await navigation.locator('a[href="/stock/inventaires"]').click();
  await page.getByLabel(stock.warehouse, { exact: true }).selectOption(warehouse);
  await page.getByRole("button", { name: stock.counts.open }).click();
  await page.getByLabel(stock.counts.countedFor.replace("{{code}}", item)).fill("7");
  await page.getByRole("button", { name: stock.save }).click();
  await expect(page.getByText(stock.counts.saved.replace("{{quantity}}", "7"))).toBeVisible();
  await page.getByRole("button", { name: stock.counts.validate }).click();
  await page.getByRole("dialog").getByRole("button", { name: stock.confirm }).click();
  await expect(page.getByRole("cell", { name: stock.statuses.VALIDATED }).first()).toBeVisible();

  await navigation.locator('a[href="/stock/mouvements"]').click();
  await expect(page.getByRole("row").filter({ hasText: stock.types.ADJUSTMENT }).filter({ hasText: item })).toBeVisible();
});
