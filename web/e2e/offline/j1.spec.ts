import { expect, test, type BrowserContext, type Page } from "@playwright/test";

import { fr } from "../../src/i18n/locales/fr";

// API simulée : ni serveur ni base. « cut » coupe l'accès à l'API, comme un réseau tombé.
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

interface Server {
  signedIn: boolean;
  cut: boolean;
  user: string;
}

async function serve(context: BrowserContext): Promise<Server> {
  const server: Server = { signedIn: true, cut: false, user: "a" };
  await context.route(
    (url) => url.pathname === "/healthz" || url.pathname.startsWith("/api/"),
    async (route) => {
      if (server.cut) return route.abort("internetdisconnected");
      const path = new URL(route.request().url()).pathname;
      if (path === "/api/v1/auth/logout") {
        server.signedIn = false;
        return route.fulfill({ status: 204 });
      }
      const other = server.user !== "a";
      const answers: Readonly<Record<string, unknown>> = {
        "/healthz": { status: "ok" },
        "/api/v1/auth/me": other ? { ...me, utilisateur: { id: id(3), email: "b@dev.vorpal.test", nom: "Autre Personne" } } : me,
        "/api/v1/navigation": navigation,
        "/api/v1/changes": { items: [], next_cursor: "curseur", has_more: false },
        "/api/v1/customers": page_(other ? [] : [customer]),
        "/api/v1/invoices": page_(other ? [] : [{ ...invoice, ...stamp }]),
        "/api/v1/invoice-summaries": { items: [{ id: id(20), customer_id: id(10), display_state: "overdue", label: "", ...amounts }] },
        "/api/v1/payments": page_(other ? [] : [payment]),
        "/api/v1/unpaid-invoices": page_(other ? [] : [{ id: id(20), invoice, ...amounts, ...stamp }]),
      };
      const found = server.signedIn ? answers[path] : undefined;
      const status = found !== undefined ? 200 : server.signedIn ? 404 : 401;
      const code = server.signedIn ? "not_found" : "session_required";
      return route.fulfill({
        status,
        contentType: status === 200 ? "application/json" : "application/problem+json",
        body: JSON.stringify(found ?? { code, status, title: code, detail: code }),
      });
    },
  );
  return server;
}

/** Contenu brut du cache local, tel qu'écrit dans le navigateur. */
function stored(page: Page): Promise<string> {
  return page.evaluate(
    () =>
      new Promise<string>((resolve, reject) => {
        const open = indexedDB.open("vorpal-offline");
        open.onerror = () => {
          reject(new Error("idb"));
        };
        open.onsuccess = () => {
          const db = open.result;
          const request = db.transaction("cache").objectStore("cache").get("state");
          request.onsuccess = () => {
            db.close();
            resolve(request.result === undefined ? "" : JSON.stringify(request.result));
          };
        };
      }),
  );
}

const LISTS = [
  { name: "customers", text: "Alpha SARL" },
  { name: "invoices", text: "F-2026-0001" },
  { name: "payments", text: "Alpha SARL" },
  { name: "unpaid", text: "F-2026-0001" },
] as const;

async function open(page: Page, name: (typeof LISTS)[number]["name"]): Promise<void> {
  await page.getByRole("link", { name: fr.ventes[name].title, exact: true }).first().click();
  await expect(page.getByRole("heading", { name: fr.ventes[name].listTitle })).toBeVisible();
}

/** Consulte les quatre listes en ligne, attend le worker et l'écriture du cache. */
async function visitAll(page: Page): Promise<void> {
  await page.goto("/");
  await page.evaluate(async () => {
    await navigator.serviceWorker.ready;
  });
  for (const list of LISTS) {
    await open(page, list.name);
    await expect(page.getByText(list.text).first()).toBeVisible();
    await expect.poll(async () => (JSON.parse((await stored(page)) || "{}") as { lists?: Record<string, unknown> }).lists?.[list.name]).toBeTruthy();
  }
}

async function expectReadOnlyLists(page: Page): Promise<void> {
  await expect(page.getByText(fr.offline.banner)).toBeVisible();
  for (const list of LISTS) {
    await open(page, list.name);
    await expect(page.getByRole("gridcell", { name: list.text }).first()).toBeVisible();
    await expect(page.getByText(fr.offline.count.replace("{{total}}", "1"))).toBeVisible();
    await expect(page.getByText(fr.offline.scope)).toBeVisible();
    for (const label of Object.values(fr.offline.actions[list.name])) {
      const button = page.getByRole("button", { name: label, exact: true });
      const queueable = list.name !== "unpaid" && label === fr.offline.actions[list.name].create;
      await (queueable ? expect(button).toBeEnabled() : expect(button).toBeDisabled());
    }
  }
}

test("réseau coupé puis rechargement : quatre listes lisibles, bandeau, écritures désactivées", async ({ page, context }) => {
  const server = await serve(context);
  await visitAll(page);
  server.cut = true;
  await context.setOffline(true);
  await page.reload();
  await expectReadOnlyLists(page);
  // Aucun jeton ni adresse dans le stockage local.
  const raw = await stored(page);
  expect(raw).not.toContain("jeton");
  expect(raw).not.toContain("@dev.vorpal.test");
});

test("réseau coupé en cours de session, sans rechargement", async ({ page, context }) => {
  const server = await serve(context);
  await visitAll(page);
  server.cut = true;
  await context.setOffline(true);
  await expectReadOnlyLists(page);
  server.cut = false;
  await context.setOffline(false);
  await expect(page.getByText(fr.offline.banner)).toHaveCount(0);
});

test("navigateur en ligne mais API injoignable", async ({ page, context }) => {
  const server = await serve(context);
  await visitAll(page);
  server.cut = true;
  await page.reload();
  await expectReadOnlyLists(page);
});

test("une requête en panne sur une liste absente du cache : erreur et « Réessayer », comme avant", async ({ page, context }) => {
  await serve(context);
  await page.route("**/api/v1/customers?**", (route) => route.abort());
  await page.goto("/");
  await open(page, "customers");
  await expect(page.getByRole("button", { name: fr.ventes.list.retry })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText(fr.offline.never)).toHaveCount(0);
});

test("déconnexion : rien ne subsiste, y compris hors ligne", async ({ page, context }) => {
  const server = await serve(context);
  await visitAll(page);
  await page.getByRole("button", { name: /^Profil : / }).click();
  await page.getByRole("menuitem", { name: fr.shell.profile.signOut }).click();
  await expect(page.getByLabel(fr.auth.login.identifier)).toBeVisible();
  await expect.poll(() => stored(page)).toBe("");
  server.cut = true;
  await context.setOffline(true);
  await page.reload();
  await expect(page.getByText(fr.auth.session.failed)).toBeVisible();
  await expect(page.getByText("Alpha SARL")).toHaveCount(0);
});

test("autre utilisateur sur le même navigateur : rien du précédent", async ({ page, context }) => {
  const server = await serve(context);
  await visitAll(page);
  server.user = "b";
  await page.reload();
  await expect.poll(() => stored(page)).toContain("Autre Personne");
  expect(await stored(page)).not.toContain("F-2026-0001");
  server.cut = true;
  await context.setOffline(true);
  await page.reload();
  await expect(page.getByText(fr.offline.banner)).toBeVisible();
  await expect(page.getByText("Alpha SARL")).toHaveCount(0);
});
