// Jalon J1 (E4d) : navigateur → API réelle → PostgreSQL. Ce fichier se trie avant zz-blocage.spec.ts.
import { expect, test } from "@playwright/test";

import { en } from "../src/i18n/locales/en";

import { resetE2eDatabase } from "./global-setup";
import { expectCompany, expectHome, fr, switchCompany } from "./support";
import { setSubscription, unique, VentesApp } from "./ventes-pages";

const { customers, invoices, payments, invoiceForm } = fr.ventes;

test.beforeEach(() => {
  resetE2eDatabase();
});

test("J1 nominal : client, facture, émission, paiement, Payée, PDF", async ({ page }) => {
  const app = new VentesApp(page);
  const name = unique("Client J1");
  await app.openHome("ventes-j1");
  await app.goTo("customers");
  await app.createCustomer(name);

  await app.goTo("invoices");
  await app.createDraft(name);
  const detail = page.getByRole("dialog", { name: fr.ventes.state.draft });
  await expect(detail.getByText(name)).toBeVisible();
  await detail.getByRole("button", { name: invoices.detail.issue, exact: true }).click();
  await page.getByRole("button", { name: fr.ventes.confirm.confirm }).click();
  await expect(page.getByText(invoices.detail.issued)).toBeVisible();
  await app.closeDetail();
  await expect(app.row(name)).toContainText(fr.ventes.state.issued);

  await app.goTo("payments");
  await app.button(payments.new).first().click();
  await app.pickCustomer(payments.columns.customer, name);
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(payments.columns.amount, { exact: true }).fill("116");
  await dialog.getByLabel(/reste dû/).fill("116");
  await dialog.getByRole("button", { name: payments.form.submit, exact: true }).click();
  await expect(dialog).toHaveCount(0);

  await app.goTo("invoices");
  await expect(app.row(name)).toContainText(fr.ventes.state.paid);
  await app.row(name).getByRole("button").click();
  const pdf = page.waitForResponse((response) => response.url().endsWith("/pdf"));
  await page.getByRole("dialog").getByRole("button", { name: invoices.detail.pdf }).click();
  const response = await pdf;
  expect(response.status()).toBe(200);
  expect(response.headers()["content-type"]).toContain("application/pdf");
  expect((await response.body()).length).toBeGreaterThan(500);
});

test("isolation : rien d'Acme n'apparaît chez Beta, et son adresse répond introuvable", async ({ page }) => {
  const app = new VentesApp(page);
  const name = unique("Client Acme");
  await app.open("ventes-iso");
  await page.getByRole("button", { name: "Ouvrir Acme Logistique" }).click();
  await app.goTo("customers");
  await app.createCustomer(name);
  await app.goTo("invoices");
  const invoiceId = await app.createDraft(name);
  await app.closeDetail();

  await switchCompany(page, "Beta Services");
  await expectCompany(page, "Beta Services");
  await expectHome(page); // la bascule ramène à l'accueil : attendre avant de naviguer
  await app.goTo("customers");
  await expect(page.getByText(customers.empty.body)).toBeVisible();
  await expect(app.row(name)).toHaveCount(0);
  await app.goTo("invoices");
  await expect(page.getByText(invoices.empty.body)).toBeVisible();
  await expect(app.row(name)).toHaveCount(0);
  expect((await page.request.get(`/api/v1/invoices/${invoiceId}`)).status()).toBe(404);
});

test("liste façon tableur : filtre, tri, colonne masquée, vue enregistrée, export xlsx", async ({ page }) => {
  const app = new VentesApp(page);
  const name = unique("Client liste");
  const view = unique("Vue");
  const currencyHeader = page.getByRole("columnheader", { name: invoices.columns.currency });
  await app.openHome("ventes-liste");
  await app.goTo("customers");
  await app.createCustomer(name);
  await app.goTo("invoices");
  await app.createDraft(name);
  await app.closeDetail();

  await page.getByLabel(invoices.filters.status).selectOption("DRAFT");
  await expect(app.row(name)).toBeVisible();
  await page.getByRole("columnheader", { name: invoices.columns.date }).click();
  await page.getByRole("button", { name: fr.dataTable.columns.menu, exact: true }).click();
  await page.getByRole("menuitemcheckbox", { name: invoices.columns.currency }).first().click();
  await page.keyboard.press("Escape");
  await expect(currencyHeader).toHaveCount(0);

  await page.getByRole("button", { name: fr.dataTable.views.menu, exact: true }).click();
  await page.getByRole("menuitem", { name: fr.dataTable.views.save }).click();
  await page.getByLabel(fr.dataTable.views.nameLabel).fill(view);
  await page.getByRole("dialog").getByRole("button", { name: fr.dataTable.views.submit, exact: true }).click();
  await page.reload();
  await expect(app.row(name)).toBeVisible();
  await expect(currencyHeader).toHaveCount(0);
  await page.getByRole("button", { name: fr.dataTable.views.menu, exact: true }).click();
  await expect(page.getByRole("menu").getByText(view)).toBeVisible();
  await page.keyboard.press("Escape");

  await page.getByRole("button", { name: fr.dataTable.export.menu, exact: true }).click();
  const download = page.waitForEvent("download");
  await page.getByRole("menuitem", { name: fr.dataTable.export.xlsxAll }).click();
  expect((await download).suggestedFilename()).toMatch(/^factures.*\.xlsx$/);
});

test("clavier seul : créer un client puis enregistrer un paiement", async ({ page }) => {
  const app = new VentesApp(page);
  const name = unique("Client clavier");
  await app.openHome("ventes-clavier");
  await page.getByRole("link", { name: customers.title, exact: true }).press("Enter");
  await app.button(customers.new).first().press("Enter");
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(customers.columns.name, { exact: true }).focus();
  await page.keyboard.type(name);
  await page.keyboard.press("Enter");
  await expect(dialog).toHaveCount(0);

  await page.getByRole("link", { name: payments.title, exact: true }).press("Enter");
  await app.button(payments.new).first().press("Enter");
  await dialog.getByRole("combobox", { name: payments.columns.customer }).focus();
  await page.keyboard.type(name);
  await expect(dialog.getByRole("option", { name })).toBeVisible();
  await page.keyboard.press("Enter");
  await dialog.getByLabel(payments.columns.amount, { exact: true }).focus();
  await page.keyboard.type("25");
  await page.keyboard.press("Enter");
  await expect(dialog).toHaveCount(0);
  await expect(app.row(name)).toBeVisible();
});

test("états : liste vide, chargement visible, erreur avec « Réessayer »", async ({ page }) => {
  const app = new VentesApp(page);
  await app.openHome("ventes-vide");
  await app.goTo("invoices");
  await expect(page.getByText(invoices.empty.body)).toBeVisible();

  await page.route("**/api/v1/customers?**", async (route) => {
    await new Promise((done) => setTimeout(done, 1_500));
    await route.abort();
  });
  await page.getByRole("link", { name: customers.title, exact: true }).click();
  await expect(page.getByText(fr.dataTable.loading).first()).toBeVisible();
  await expect(page.getByText(fr.ventes.list.error)).toBeVisible({ timeout: 20_000 });
  await page.unroute("**/api/v1/customers?**");
  await app.button(fr.ventes.list.retry).click();
  await expect(page.getByText(customers.empty.body)).toBeVisible();
});

test("lecture seule : écriture refusée et traduite, puis boutons désactivés avec raison", async ({ page }) => {
  test.setTimeout(100_000);
  const app = new VentesApp(page);
  await app.openHome("ventes-lecture");
  await app.goTo("customers");
  await app.button(customers.new).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(customers.columns.name, { exact: true }).fill("Client refusé");
  try {
    setSubscription("beta", "grace");
    await page.waitForTimeout(31_000); // le serveur relit l'abonnement toutes les 30 s au plus
    await dialog.getByRole("button", { name: customers.form.submit }).click();
    await expect(dialog.getByText(fr.errors.codes.subscription_read_only)).toBeVisible();
    await page.reload();
    await expect(page.getByText(fr.ventes.readOnly.banner)).toBeVisible();
    await expect(app.button(customers.new).first()).toBeDisabled();
    await app.goTo("invoices");
    await expect(app.button(invoiceForm.open)).toBeDisabled();
    await expect(page.getByText(fr.ventes.readOnly.reason).first()).toBeVisible();
    expect((await page.request.get("/api/v1/invoices")).status()).toBe(200);
  } finally {
    setSubscription("beta", "actif");
  }
});

test("anglais : créer un client et un brouillon", async ({ page }) => {
  const app = new VentesApp(page);
  const name = unique("English customer");
  await app.openHome("ventes-en");
  await page.getByRole("button", { name: en.language.en }).click();
  const english = new VentesApp(page, en);
  await english.goTo("customers");
  await english.createCustomer(name);
  await english.goTo("invoices");
  await english.createDraft(name);
  await expect(page.getByRole("button", { name: en.ventes.invoices.detail.issue })).toBeVisible();
});
