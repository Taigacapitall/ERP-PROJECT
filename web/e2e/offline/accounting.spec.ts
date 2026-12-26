// I3 : parcours principal de la comptabilité, API simulée (le parcours serveur est prouvé par pytest).
import { expect, test } from "@playwright/test";

const company = { id: "c1", slug: "acme", nom: "Acme Logistique", statut: "active" };
const me = {
  csrf_token: "jeton",
  entreprise: company,
  entreprises: [company],
  must_change_password: false,
  must_enroll_2fa: false,
  permissions: ["compta.view", "compta.post"],
  role: "comptable",
  utilisateur: { id: "u1", email: "compta@exemple.cd", nom: "Comptable" },
};
const entry = {
  id: "e1", number: "OD-2026-000001", journal_code: "OD", entry_date: "2026-03-10", fiscal_year: "2026",
  currency: "USD", company_currency: "USD", exchange_rate: "1", kind: "NORMAL", label: "Apport", reference: "",
  reversal_of: null, reversed_by: null, total_debit: "100.00", total_credit: "100.00", lines: [],
  version: 1, etag: '"v1"', updated_at: "2026-03-10T10:00:00Z",
};

test("saisir une écriture puis la retrouver dans la liste", async ({ page }) => {
  let posted: unknown = null;
  let idempotencyKey: string | null = null;
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace("/api/v1", "");
    const reply = (body: unknown, status = 200) => route.fulfill({ status, json: body });
    if (path === "/auth/me") return reply(me);
    if (path === "/navigation") return reply({ entreprise: "acme", modules: [] });
    if (path === "/accounting/journals") {
      return reply({ items: [{ code: "OD", name: "Opérations diverses", kind: "MISC", currency: null, is_active: true, default_account: null }] });
    }
    if (path === "/accounting/entries" && request.method() === "POST") {
      posted = request.postDataJSON();
      idempotencyKey = await request.headerValue("idempotency-key");
      return reply(entry, 201);
    }
    if (path === "/accounting/entries") {
      return reply({ items: posted === null ? [] : [entry], next_cursor: null, has_more: false });
    }
    return reply({ code: "not_found", status: 404 }, 404);
  });

  await page.goto("/comptabilite/ecritures");
  await page.getByRole("button", { name: "Nouvelle écriture" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Journal").selectOption("OD");
  await dialog.getByLabel("Date").fill("2026-03-10");
  const accounts = dialog.getByLabel("Compte");
  await accounts.nth(0).fill("571100");
  await accounts.nth(1).fill("101000");
  await dialog.getByLabel("Débit").nth(0).fill("100");
  await dialog.getByLabel("Crédit").nth(1).fill("100");
  await dialog.getByRole("button", { name: "Comptabiliser" }).click();

  await expect(page.getByText("OD-2026-000001")).toBeVisible();
  expect(idempotencyKey).toBeTruthy();
  expect(posted).toMatchObject({ journal_code: "OD", currency: "USD", exchange_rate: null });
});
