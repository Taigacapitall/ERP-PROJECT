import { expect, test, type BrowserContext } from "@playwright/test";

import { fr } from "../../src/i18n/locales/fr";

// J2, API simulée : réseau coupé, saisie, rechargement, retour. Contre `vite build` + `vite preview`.
const id = (n: number) => `20000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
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
const empty = { items: [], next_cursor: null, has_more: false };

async function serve(context: BrowserContext) {
  const server = { cut: false, posts: [] as string[] };
  await context.route(
    (url) => url.pathname === "/healthz" || url.pathname.startsWith("/api/"),
    async (route) => {
      if (server.cut) return route.abort("internetdisconnected");
      const request = route.request();
      const path = new URL(request.url()).pathname;
      if (request.method() === "POST" && path === "/api/v1/customers") {
        server.posts.push((request.postDataJSON() as { name: string }).name);
        return route.fulfill({ status: 201, contentType: "application/json", body: "{}" });
      }
      const answers: Record<string, unknown> = {
        "/healthz": { status: "ok" },
        "/api/v1/auth/me": me,
        "/api/v1/navigation": navigation,
        "/api/v1/changes": { items: [], next_cursor: "c", has_more: false },
        "/api/v1/customers": empty,
      };
      const found = answers[path];
      return route.fulfill({
        status: found === undefined ? 404 : 200,
        contentType: found === undefined ? "application/problem+json" : "application/json",
        body: JSON.stringify(found ?? { code: "not_found", status: 404 }),
      });
    },
  );
  return server;
}

test("J2 : deux clients saisis hors ligne, rechargement, envoi en ordre et une seule fois", async ({ page, context }) => {
  const server = await serve(context);
  await page.goto("/ventes/clients");
  await page.evaluate(async () => {
    await navigator.serviceWorker.ready;
  });
  await expect(page.getByRole("heading", { name: fr.ventes.customers.listTitle })).toBeVisible();
  server.cut = true;
  await context.setOffline(true);
  await page.reload();
  for (const name of ["Premier", "Second"]) {
    await page.getByRole("button", { name: fr.offline.actions.customers.create, exact: true }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel(fr.ventes.customers.columns.name, { exact: true }).fill(name);
    await dialog.getByRole("button", { name: fr.queue.submit }).click();
    await expect(dialog).toHaveCount(0);
  }
  await page.reload();
  await expect(page.getByRole("button", { name: fr.queue.counter.replace("{{total}}", "2") })).toBeVisible();
  expect(server.posts).toEqual([]);
  server.cut = false;
  await context.setOffline(false);
  await expect.poll(() => server.posts).toEqual(["Premier", "Second"]);
  await expect(page.getByRole("button", { name: fr.queue.counter.replace("{{total}}", "2") })).toHaveCount(0);
});
