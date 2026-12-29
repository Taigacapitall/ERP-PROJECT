// I4 : navigateur → API réelle → PostgreSQL. Un parcours certifié et un parcours rejeté, en simulation.
import { expect, test, type Page } from "@playwright/test";

import { resetE2eDatabase } from "./global-setup";
import { fr } from "./support";
import { VentesApp } from "./ventes-pages";

test.beforeEach(() => {
  resetE2eDatabase();
});

/** Crée et émet une facture par l'API (session du navigateur), avec ou sans NIF client. */
async function issuedInvoice(page: Page, nif: string | null): Promise<string> {
  const me = (await (await page.request.get("/api/v1/auth/me")).json()) as { csrf_token: string };
  const headers = () => ({ "X-CSRF-Token": me.csrf_token, "Idempotency-Key": crypto.randomUUID() });
  const post = async (path: string, data: unknown) => {
    const response = await page.request.post(`/api/v1${path}`, { data, headers: headers() });
    expect(response.ok(), await response.text()).toBeTruthy();
    return (await response.json()) as { id: string; number: string; partner: { id: string } };
  };
  const customer = await post("/customers", {
    name: `Client DGI ${crypto.randomUUID().slice(0, 8)}`,
    rccm: "CD/LSH/RCCM/1",
    address: "Lubumbashi",
    ...(nif === null ? {} : { nif }),
  });
  const draft = await post("/invoices", {
    customer_id: customer.partner.id,
    due_date: "2027-12-31",
    lines: [{ designation: "Prestation", quantity: "1", unit_price_ht: "100.00", tax_group: "A" }],
  });
  return (await post(`/invoices/${draft.id}/issue`, {})).number;
}

async function submit(page: Page, number: string): Promise<void> {
  await page.goto("/dgi/certification");
  await expect(page.getByText(fr.dgi.banner)).toBeVisible();
  await page.getByLabel(fr.dgi.invoice).selectOption({ label: number });
  await page.getByRole("button", { name: fr.dgi.submit }).press("Enter");
}

for (const scenario of [
  { title: "certifié", nif: "A1234567B", group: fr.dgi.groups.certified, detail: "SIMULATION-" },
  { title: "rejeté", nif: null, group: fr.dgi.groups.rejected, detail: "VALIDATION_FAILED" },
]) {
  test(`parcours ${scenario.title} en simulation`, async ({ page }) => {
    const app = new VentesApp(page);
    await app.openHome("ventes-j1");
    const number = await issuedInvoice(page, scenario.nif);
    await submit(page, number);
    const row = page.getByRole("table", { name: scenario.group }).getByRole("row").filter({ hasText: number });
    await expect(row).toContainText(scenario.detail);
  });
}
