// API simulée (U-8) : ni serveur ni base, données et date figées.
import { expect, type Page } from "@playwright/test";

import { fr } from "../../src/i18n/locales/fr";

export const NOW = new Date("2026-12-20T09:00:00Z");
const id = (n: number) => `10000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const money = (amount: string) => ({ amount, currency: "USD" });
const page_ = (items: unknown[]) => ({ items, next_cursor: null, has_more: false });
const stamp = { version: 1, etag: '"v1"', updated_at: "2026-12-01T10:00:00Z" };

const company = { id: id(1), slug: "acme", nom: "Acme Logistique", statut: "active" };
const me = {
  csrf_token: "jeton",
  entreprise: company,
  entreprises: [company],
  must_change_password: false,
  must_enroll_2fa: false,
  permissions: ["ventes.view", "ventes.create", "ventes.confirm", "ventes.admin"],
  role: "administrateur",
  utilisateur: { id: id(2), email: "admin@dev.vorpal.test", nom: "Administrateur Acme" },
};
const navigation = {
  entreprise: "acme",
  modules: [
    {
      id: "ventes",
      maturity: "stable",
      label: { fr: "Ventes", en: "Sales" },
      items: (
        [
          ["/ventes/clients", "Clients", "Customers"],
          ["/ventes/factures", "Factures", "Invoices"],
          ["/ventes/paiements", "Paiements", "Payments"],
          ["/ventes/impayes", "Impayés", "Unpaid"],
        ] as const
      ).map(([route, french, english]) => ({ route, label: { fr: french, en: english } })),
    },
  ],
};
const customer = {
  partner: { id: id(10), name: "Alpha SARL", partner_type: "client", nif: null, rccm: null, address: null },
  contacts: [],
  payment_terms: { days: 30, label: "30j" },
  preferred_currency: "USD",
  is_active: true,
  ...stamp,
};
const invoice = {
  id: id(20),
  customer_id: id(10),
  invoice_date: "2026-11-01",
  due_date: "2026-12-01",
  currency: "USD",
  lines: [],
  invoice_type: "vente",
  number: "F-2026-0001",
  status: "VALIDATED",
  order_id: null,
  original_invoice_id: null,
  original_invoice_number: null,
  total_ht: money("100.00"),
  total_vat: money("16.00"),
  total_ttc: money("116.00"),
  paid_amount: money("0.00"),
  fiscal_stamp: null,
  rejection_reason: null,
};
const amounts = { customer_name: "Alpha SARL", credited: money("0.00"), paid: money("0.00"), net_due: money("116.00"), days_overdue: 19 };
const payment = {
  id: id(30),
  customer_id: id(10),
  amount: money("100.00"),
  payment_date: "2026-12-10",
  method: "CASH",
  reference: null,
  order_id: null,
  status: "RECORDED",
  allocations: [],
  ...stamp,
};

const ANSWERS: Readonly<Record<string, unknown>> = {
  "/healthz": { status: "ok" },
  "/api/v1/auth/me": me,
  "/api/v1/navigation": navigation,
  "/api/v1/customers": page_([customer]),
  [`/api/v1/customers/${id(10)}`]: customer,
  "/api/v1/invoices": page_([{ ...invoice, ...stamp }]),
  [`/api/v1/invoices/${id(20)}`]: { invoice, ...amounts, label: "", cancelled: false },
  "/api/v1/invoice-summaries": { items: [{ id: id(20), customer_id: id(10), display_state: "overdue", label: "", ...amounts }] },
  "/api/v1/payments": page_([payment]),
  "/api/v1/unpaid-invoices": page_([{ id: id(20), invoice, ...amounts, ...stamp }]),
  "/api/v1/tax-groups": { items: [{ code: "A", label: "TVA 16 %", vat_rate: "16", is_out_of_scope: false }] },
};

export async function mockApi(page: Page, signedIn = true): Promise<void> {
  await page.clock.setFixedTime(NOW);
  // Prédicat sur le chemin : un motif « **/api/** » attraperait aussi les modules source `src/api/…`.
  await page.route(
    (url) => url.pathname === "/healthz" || url.pathname.startsWith("/api/"),
    async (route) => {
      const path = new URL(route.request().url()).pathname;
      const found = signedIn || path === "/healthz" ? ANSWERS[path] : undefined;
      const status = found !== undefined ? 200 : signedIn ? 404 : 401;
      const code = signedIn ? "not_found" : "session_required";
      await route.fulfill({
        status,
        contentType: status === 200 ? "application/json" : "application/problem+json",
        body: JSON.stringify(found ?? { code, status, title: code, detail: code }),
      });
    },
  );
}

export async function settled(page: Page): Promise<void> {
  await page.waitForLoadState("networkidle");
  await expect(page.getByText(fr.ventes.list.loading)).toHaveCount(0);
  await page.evaluate(async () => {
    await document.fonts.ready;
  });
}
