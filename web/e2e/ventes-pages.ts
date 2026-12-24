// Objets de page des parcours Ventes : les tests décrivent le métier, ces classes connaissent l'écran.
import { execFileSync } from "node:child_process";
import { resolve } from "node:path";

import { expect, type Locator, type Page } from "@playwright/test";

import type { Translation } from "../src/i18n/locales/fr";

import { expectHome, fr, signIn } from "./support";

/** Nom unique : les données Ventes ne sont pas remises à zéro d'une exécution à l'autre. */
export const unique = (label: string): string => `${label} ${String(Date.now())}-${String(Math.floor(Math.random() * 1e4))}`;

export function setSubscription(company: string, status: "actif" | "grace"): void {
  const url = (process.env.VORPAL_CONTROL_DATABASE_URL ?? "").replace(/^postgresql:\/\//, "postgresql+psycopg://");
  execFileSync(
    process.env.VORPAL_PYTHON ?? "python",
    ["scripts/c7_subscription.py", "--control-url", url, "set", "--entreprise", company, "--statut", status,
      "--echeance", "aucune", "--operateur", "e2e", "--motif", "parcours"],
    { cwd: resolve(import.meta.dirname, "..", ".."), stdio: ["ignore", "ignore", "inherit"] },
  );
}

export class VentesApp {
  constructor(
    readonly page: Page,
    readonly text: Translation = fr,
  ) {}

  async open(account: string): Promise<void> {
    await signIn(this.page, account);
  }

  async openHome(account: string): Promise<void> {
    await this.open(account);
    await expectHome(this.page);
  }

  async goTo(screen: "customers" | "invoices" | "payments"): Promise<void> {
    const { ventes } = this.text;
    await this.page.getByRole("link", { name: ventes[screen].title, exact: true }).click();
    await expect(this.page.getByRole("heading", { name: ventes[screen].listTitle })).toBeVisible();
  }

  button(name: string): Locator {
    return this.page.getByRole("button", { name, exact: true });
  }

  row(content: string): Locator {
    return this.page.getByRole("row").filter({ hasText: content });
  }

  async pickCustomer(label: string, name: string): Promise<void> {
    const dialog = this.page.getByRole("dialog");
    await dialog.getByRole("combobox", { name: label }).fill(name);
    await dialog.getByRole("option", { name }).click();
  }

  async createCustomer(name: string): Promise<void> {
    const { customers } = this.text.ventes;
    await this.button(customers.new).first().click();
    const dialog = this.page.getByRole("dialog");
    await dialog.getByLabel(customers.columns.name, { exact: true }).fill(name);
    await dialog.getByRole("button", { name: customers.form.submit }).click();
    await expect(dialog).toHaveCount(0);
  }

  /** Crée un brouillon d'une ligne ; le détail s'ouvre ensuite. Renvoie son identifiant. */
  async createDraft(customer: string): Promise<string> {
    const form = this.text.ventes.invoiceForm;
    const cell = (column: string) => form.cell.replace("{{column}}", column).replace("{{line}}", "1");
    await this.button(form.open).click();
    await this.pickCustomer(form.customer, customer);
    const dialog = this.page.getByRole("dialog");
    await dialog.getByRole("button", { name: new RegExp(form.useSuggestion.split("{{")[0] ?? "") }).click();
    await dialog.getByLabel(cell(form.line.designation)).fill("Prestation de transport");
    await dialog.getByLabel(cell(form.line.unitPrice)).fill(this.text === fr ? "100,00" : "100.00");
    const created = this.page.waitForResponse(
      (response) => response.url().endsWith("/api/v1/invoices") && response.request().method() === "POST",
    );
    await dialog.getByRole("button", { name: form.submit }).click();
    const response = await created;
    expect(response.status()).toBe(201);
    return ((await response.json()) as { id: string }).id;
  }

  async closeDetail(): Promise<void> {
    await this.page.getByRole("dialog").getByRole("button", { name: this.text.ventes.invoices.detail.close }).click();
    await expect(this.page.getByRole("dialog")).toHaveCount(0);
  }
}
