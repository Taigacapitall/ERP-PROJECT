import { expect, test, type BrowserContext } from "@playwright/test";

import { fr } from "../../src/i18n/locales/fr";

const company = { id: "c1", slug: "acme", nom: "Acme Logistique", statut: "active" };
const me = {
  csrf_token: "jeton",
  entreprise: company,
  entreprises: [company],
  must_change_password: false,
  must_enroll_2fa: false,
  permissions: ["ventes.view", "ventes.create"],
  role: "administrateur",
  utilisateur: { id: "u1", email: "admin@dev.vorpal.test", nom: "Administrateur" },
};
const navigation = {
  entreprise: "acme",
  modules: [{ id: "ventes", maturity: "stable", label: { fr: "Ventes", en: "Sales" }, items: [{ route: "/ventes/clients", label: { fr: "Clients", en: "Customers" } }] }],
};
const customers = {
  items: [{ partner: { id: "p1", name: "Alpha SARL", partner_type: "client", nif: null, rccm: null, address: null }, contacts: [], payment_terms: { days: 30, label: "30j" }, preferred_currency: "USD", is_active: true, version: 1, etag: '"v1"', updated_at: "2026-12-01T10:00:00Z" }],
  next_cursor: null,
  has_more: false,
};

/** Imite la coque : le « disque » survit au rechargement, `cut` fait tomber le réseau. */
async function shell(context: BrowserContext, status = "ok", licence = { write: true, reason: "ok" }) {
  const disk = new Map<string, { value: string | null; rev: number }>();
  const server = { cut: false, syncs: 0 };
  await context.exposeFunction("fakeInvoke", (command: string, args: Record<string, unknown>) => {
    if (command === "desktop_status") return { code: status, detail: "/chemin" };
    if (command === "api_request") {
      if (server.cut) return { failed: true };
      const { path } = args.request as { path: string };
      const route = path.split("?")[0];
      const data = route === "/api/v1/auth/me" ? me : route === "/api/v1/navigation" ? navigation : route === "/api/v1/customers" ? customers : null;
      return {
        status: data === null ? 404 : 200,
        headers: [["content-type", "application/json"]],
        body: Array.from(Buffer.from(JSON.stringify(data ?? { code: "not_found", status: 404 }))),
      };
    }
    if (command === "licence_sync") {
      server.syncs += 1;
      return server.cut ? { failed: true } : licence;
    }
    if (command === "update_install") return "none";
    const name = args.name as string;
    const current = disk.get(name) ?? { value: null, rev: 0 };
    if (command === "store_read") return current;
    disk.set(name, { value: args.value as string | null, rev: current.rev + 1 });
    return true;
  });
  await context.addInitScript(() => {
    const scope = window as unknown as Record<string, unknown>;
    scope.__TAURI_INTERNALS__ = {
      invoke: async (command: string, args: unknown) => {
        const reply = await (scope.fakeInvoke as (c: string, a: unknown) => Promise<{ failed?: boolean }>)(command, args ?? {});
        if (reply.failed === true) throw new Error("network");
        return reply;
      },
    };
  });
  return { disk, server };
}

test("données persistantes, puis démarrage sans réseau, sans service worker", async ({ page, context }) => {
  const { disk, server } = await shell(context);
  await page.goto("/ventes/clients");
  await expect(page.getByText("Alpha SARL").first()).toBeVisible();
  await expect.poll(() => disk.get("cache")?.value ?? "").toContain("Alpha SARL");
  expect(disk.get("cache")?.value).not.toContain("jeton");
  server.cut = true;
  await page.reload();
  await expect(page.getByText(fr.offline.banner)).toBeVisible();
  await expect(page.getByRole("gridcell", { name: "Alpha SARL" }).first()).toBeVisible();
  expect(await page.evaluate(async () => (await navigator.serviceWorker.getRegistrations()).length)).toBe(0);
  expect(await page.evaluate(async () => (await indexedDB.databases()).length)).toBe(0);
});

test("coffre indisponible : message, aucun écran", async ({ page, context }) => {
  await shell(context, "keyring");
  await page.goto("/");
  await expect(page.getByRole("alert")).toHaveText(fr.desktop.keyring);
});

test("poste non payé : lecture seule annoncée, vérification au clavier", async ({ page, context }) => {
  await shell(context, "ok", { write: false, reason: "expire" });
  await page.goto("/ventes/clients");
  await expect(page.getByText(fr.desktop.licence.expire)).toBeVisible();
  await page.getByRole("button", { name: fr.desktop.check }).press("Enter");
  await page.getByRole("button", { name: fr.desktop.update }).press("Enter");
  await expect(page.getByText(fr.desktop.updates.none)).toBeVisible();
  await expect(page.getByText("Alpha SARL").first()).toBeVisible();
});

test("J6c : retour sur la fenêtre, puis serveur injoignable", async ({ page, context }) => {
  const licence = { write: true, reason: "ok" };
  const { server } = await shell(context, "ok", licence);
  await page.goto("/ventes/clients");
  await page.getByRole("button", { name: fr.desktop.check }).click();
  await expect(page.getByText(fr.desktop.licence.ok)).toBeVisible();
  Object.assign(licence, { write: false, reason: "expire" });
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.getByText(fr.desktop.licence.expire)).toBeVisible();
  server.cut = true;
  const before = server.syncs;
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect.poll(() => server.syncs).toBeGreaterThan(before);
  await expect(page.getByText(fr.desktop.licence.expire)).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("J6c : une écriture relance la vérification", async ({ page, context }) => {
  const licence = { write: true, reason: "ok" };
  const { server } = await shell(context, "ok", licence);
  await page.goto("/ventes/clients");
  await expect(page.getByText("Alpha SARL").first()).toBeVisible();
  await page.getByRole("button", { name: /^Profil/ }).click();
  Object.assign(licence, { write: false, reason: "revoque" });
  const before = server.syncs;
  await page.getByText(fr.shell.profile.signOut).click();
  await expect.poll(() => server.syncs).toBeGreaterThan(before);
  await expect(page.getByText(fr.desktop.licence.revoque)).toBeVisible();
});
