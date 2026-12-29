import AxeBuilder from "@axe-core/playwright";
import { expect, test, type BrowserContext, type Page } from "@playwright/test";

import { fr } from "../../src/i18n/locales/fr";

// J3b, API simulée : saisie hors ligne refusée au retour, comparaison, correction, abandon, historique.
const id = (n: number) => `30000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const company = { id: id(1), slug: "acme", nom: "Acme", statut: "active" };
const me = {
  csrf_token: "jeton",
  entreprise: company,
  entreprises: [company],
  must_change_password: false,
  must_enroll_2fa: false,
  permissions: ["ventes.view", "ventes.create"],
  role: "administrateur",
  utilisateur: { id: id(2), email: "a@dev.vorpal.test", nom: "Personne A" },
};
const navigation = {
  entreprise: "acme",
  modules: [{ id: "ventes", maturity: "stable", label: { fr: "Ventes", en: "Sales" }, items: [{ route: "/ventes/clients", label: { fr: "Clients", en: "Customers" } }] }],
};

async function serve(context: BrowserContext) {
  const server = { cut: false, refuse: 422 as 422 | 409 | null, exists: false, posts: [] as string[] };
  await context.route(
    (url) => url.pathname === "/healthz" || url.pathname.startsWith("/api/"),
    async (route) => {
      if (server.cut) return route.abort("internetdisconnected");
      const request = route.request();
      const path = new URL(request.url()).pathname;
      const reply = (status: number, body: unknown) =>
        route.fulfill({ status, contentType: status < 400 ? "application/json" : "application/problem+json", body: JSON.stringify(body) });
      if (request.method() === "POST" && path === "/api/v1/customers") {
        server.posts.push((request.postDataJSON() as { name: string }).name);
        if (server.refuse === null) return reply(201, {});
        const code = server.refuse === 409 ? "duplicate_id" : "validation_error";
        return reply(server.refuse, { code, status: server.refuse });
      }
      if (path.startsWith("/api/v1/customers/") && server.exists) {
        return reply(200, { partner: { name: "Version du serveur", nif: null, rccm: null, address: null }, is_active: true });
      }
      const answers: Record<string, unknown> = {
        "/healthz": { status: "ok" },
        "/api/v1/auth/me": me,
        "/api/v1/navigation": navigation,
        "/api/v1/changes": { items: [], next_cursor: "c", has_more: false },
        "/api/v1/customers": { items: [], next_cursor: null, has_more: false },
      };
      const found = answers[path];
      return found === undefined ? reply(404, { code: "not_found", status: 404 }) : reply(200, found);
    },
  );
  return server;
}

/** Saisit un client hors ligne, rétablit le réseau, et ouvre l'écran une fois le refus reçu. */
async function refusedCustomer(page: Page, context: BrowserContext, server: Awaited<ReturnType<typeof serve>>) {
  await page.goto("/ventes/clients");
  await page.evaluate(async () => {
    await navigator.serviceWorker.ready;
  });
  await expect(page.getByRole("heading", { name: fr.ventes.customers.listTitle })).toBeVisible();
  server.cut = true;
  await context.setOffline(true);
  await page.reload();
  await page.getByRole("button", { name: fr.offline.actions.customers.create, exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(fr.ventes.customers.columns.name, { exact: true }).fill("Saisie");
  await dialog.getByRole("button", { name: fr.queue.submit }).click();
  await expect(dialog).toHaveCount(0);
  server.cut = false;
  await context.setOffline(false);
  await expect.poll(() => server.posts).toEqual(["Saisie"]);
  await page.getByRole("link", { name: new RegExp(fr.queue.history.title) }).click();
  await expect(page.getByRole("heading", { name: fr.queue.review_title })).toBeVisible();
}

const card = (page: Page) => page.getByRole("listitem", { name: "Saisie" });
const journal = (page: Page) => page.getByRole("list", { name: fr.queue.journal });

async function correctByKeyboard(page: Page, name: string) {
  await card(page).getByText(fr.queue.correct).focus();
  await page.keyboard.press("Enter");
  await card(page).getByLabel(fr.queue.fields.name).fill(name);
  await page.keyboard.press("Tab");
  await expect(card(page).getByRole("button", { name: fr.queue.resend })).toBeFocused();
  await page.keyboard.press("Enter");
}

async function expectAccessible(page: Page) {
  const report = await new AxeBuilder({ page }).include("main").analyze();
  expect(report.violations.map((violation) => violation.id)).toEqual([]);
}

test("J3b : refus, serveur à côté, correction au clavier, historique après rechargement", async ({ page, context }) => {
  const server = await serve(context);
  await refusedCustomer(page, context, server);
  await expect(card(page).getByText(fr.queue.codes.validation_error)).toBeVisible();
  await expect(card(page).getByText(fr.queue.server.absent)).toBeVisible();
  await expectAccessible(page);
  server.refuse = null;
  await correctByKeyboard(page, "Saisie corrigée");
  await expect(page.getByText(fr.queue.outcome.applied)).toBeFocused();
  expect(server.posts).toEqual(["Saisie", "Saisie corrigée"]);
  await page.reload();
  for (const event of [fr.queue.history.event.refused, fr.queue.history.event.corrected, fr.queue.history.event.sent]) {
    await expect(journal(page).getByText(new RegExp(event)).first()).toBeVisible();
  }
  await expectAccessible(page);
});

test("J3b : correction non appliquée, serveur illisible hors ligne, abandon", async ({ page, context }) => {
  const server = await serve(context);
  await refusedCustomer(page, context, server);
  server.exists = true;
  server.refuse = 409;
  await correctByKeyboard(page, "Saisie corrigée");
  await expect(page.getByText(fr.queue.outcome.refused)).toBeVisible();
  await expect(card(page).getByText(fr.queue.codes.already_on_server)).toBeVisible();
  await expect(card(page).getByText("Version du serveur")).toBeVisible();
  await expect(journal(page).getByText(new RegExp(`· ${fr.queue.history.event.sent}$`))).toHaveCount(0);
  server.cut = true;
  await context.setOffline(true);
  await page.reload();
  await expect(card(page).getByText(fr.queue.server.unavailable)).toBeVisible();
  await expect(card(page).getByText("Saisie corrigée")).toBeVisible();
  await expectAccessible(page);
  await card(page).getByRole("button", { name: fr.queue.discard }).focus();
  await page.keyboard.press("Enter");
  await expect(card(page).getByRole("button", { name: fr.queue.discardConfirm })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(card(page)).toHaveCount(0);
  await expect(journal(page).getByText(new RegExp(fr.queue.history.event.discarded))).toBeVisible();
});
