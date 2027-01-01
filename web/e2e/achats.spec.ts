// I1 : navigateur → API réelle → PostgreSQL. Fournisseur, commande, réception partielle, facture, dette.
import { expect, test } from "@playwright/test";

import { resetE2eDatabase } from "./global-setup";
import { fr } from "./support";
import { VentesApp } from "./ventes-pages";

test.beforeEach(() => {
  resetE2eDatabase();
});

test("parcours fournisseur, commande, réception, facture, au clavier", async ({ page }) => {
  const t = fr.achats;
  await new VentesApp(page).openHome("ventes-j1");
  const suffix = crypto.randomUUID().slice(0, 8);
  const name = `Fournisseur ${suffix}`;
  const reference = `F-${suffix}`;

  await page.goto("/achats/fournisseurs");
  await page.getByLabel(t.name).fill(name);
  await page.getByLabel(t.nif).fill("A123");
  await page.getByRole("button", { name: t.addSupplier }).press("Enter");
  await expect(page.getByRole("cell", { name, exact: true })).toBeVisible();

  // La réception exige un article du catalogue du stock.
  const item = `ART-${suffix}`.toUpperCase();
  await page.goto("/stock/articles");
  await page.getByRole("button", { name: fr.stock.items.new }).click();
  const form = page.getByRole("dialog");
  await form.getByLabel(fr.stock.code, { exact: true }).fill(item);
  await form.getByLabel(fr.stock.name, { exact: true }).fill("Câble");
  await form.getByRole("button", { name: fr.stock.save }).click();
  await expect(form).toHaveCount(0);

  await page.goto("/achats/commandes");
  await page.getByLabel(t.supplier).selectOption({ label: name });
  await page.getByLabel(t.item).selectOption(item);
  await page.getByLabel(t.quantity).fill("10");
  await page.getByLabel(t.price).fill("5,00");
  await page.getByRole("button", { name: t.addOrder }).press("Enter");
  const row = page.getByRole("row").filter({ hasText: name });
  await row.getByRole("button", { name: /^Confirmer/ }).press("Enter");
  await row.getByRole("button", { name: /^Réceptionner/ }).press("Enter");
  await page.getByRole("form", { name: t.receipt }).getByRole("textbox").fill("4");
  await page.getByRole("button", { name: t.saveReceipt }).press("Enter");
  await expect(row.getByText(t.statuses.PARTIALLY_RECEIVED)).toBeVisible();

  const number = await row.getByRole("cell").first().innerText();

  await page.goto("/achats/factures");
  await page.getByLabel(t.order).selectOption({ label: number });
  await page.getByLabel(t.reference).fill(reference);
  await page.getByLabel(/Câble/).fill("4");
  await page.getByRole("button", { name: t.addInvoice }).press("Enter");
  await expect(page.getByRole("cell", { name: reference, exact: true })).toBeVisible();

  await page.goto("/achats/dettes");
  await expect(page.getByRole("row").filter({ hasText: name })).toContainText("23,20");
});
