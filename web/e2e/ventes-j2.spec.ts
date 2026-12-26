// Jalon J2 : file d'écriture contre l'API réelle et PostgreSQL.
import { expect, test, type Page } from "@playwright/test";

import { resetE2eDatabase } from "./global-setup";
import { fr } from "./support";
import { unique, VentesApp } from "./ventes-pages";

const { customers } = fr.ventes;

// Premier chargement par le serveur de développement : lent sur une machine modeste.
test.describe.configure({ timeout: 90_000 });

async function openHome(app: VentesApp) {
  await app.open("ventes-j1");
  await expect(app.page.getByRole("heading", { name: fr.shell.home.title, exact: true, level: 1 })).toBeVisible({ timeout: 30_000 });
}

test.beforeEach(() => {
  resetE2eDatabase();
});

async function fillCustomer(page: Page, name: string) {
  await page.getByRole("button", { name: customers.new, exact: true }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(customers.columns.name, { exact: true }).fill(name);
  return dialog;
}

const found = async (page: Page, name: string) =>
  ((await (await page.request.get(`/api/v1/customers?filter%5Bname%5D%5Bcontains%5D=${encodeURIComponent(name)}`)).json()) as { items: unknown[] }).items.length;

const counter = (page: Page, total: number) => page.getByRole("button", { name: fr.queue.counter.replace("{{total}}", String(total)) });

test("coupure, saisie, retour : une seule création", async ({ page, context }) => {
  const app = new VentesApp(page);
  const name = unique("Client J2");
  await openHome(app);
  await app.goTo("customers");
  const dialog = await fillCustomer(page, name);
  await context.setOffline(true);
  await dialog.getByRole("button", { name: fr.queue.submit }).click();
  await expect(counter(page, 1)).toBeVisible();
  await context.setOffline(false);
  await expect(counter(page, 1)).toHaveCount(0);
  expect(await found(page, name)).toBe(1);
});

test("réponse perdue puis clé inconnue du serveur (expirée) : aucun doublon", async ({ page }) => {
  const app = new VentesApp(page);
  const name = unique("Client perdu");
  await openHome(app);
  await app.goTo("customers");
  let posts = 0;
  let reads = 0;
  await page.route("**/api/v1/customers", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    posts += 1;
    if (posts === 1) {
      await route.fetch(); // le serveur écrit, la réponse se perd
      return route.abort();
    }
    // Clé différente : pour le serveur, c'est exactement une clé expirée et purgée.
    return route.continue({ headers: { ...route.request().headers(), "idempotency-key": `expiree-${String(Date.now())}` } });
  });
  // La première lecture ment (404) pour forcer le renvoi : le serveur doit refuser l'identifiant.
  await page.route(/\/api\/v1\/customers\/[0-9a-f-]{36}$/, async (route) => {
    reads += 1;
    if (reads === 1) return route.fulfill({ status: 404, contentType: "application/problem+json", body: '{"code":"not_found","status":404}' });
    return route.continue();
  });
  const dialog = await fillCustomer(page, name);
  await dialog.getByRole("button", { name: customers.form.submit }).click();
  await dialog.getByRole("button", { name: fr.queue.submit }).click();
  await expect(dialog).toHaveCount(0);
  await expect.poll(() => reads).toBe(2);
  await expect(counter(page, 1)).toHaveCount(0);
  expect(posts).toBe(2);
  expect(await found(page, name)).toBe(1);
});

test("100 opérations rejouées en moins de 30 s", async ({ page }) => {
  const app = new VentesApp(page);
  const prefix = unique("Lot");
  await openHome(app);
  await app.goTo("customers");
  await page.evaluate(async (name) => {
    const me = (await (await fetch("/api/v1/auth/me")).json()) as { utilisateur: { id: string }; entreprise: { id: string } };
    const operations = Array.from({ length: 100 }, (_, n) => ({
      kind: "customer.create",
      entityId: crypto.randomUUID(),
      idempotencyKey: crypto.randomUUID(),
      owner: { userId: me.utilisateur.id, companyId: me.entreprise.id },
      createdAt: Date.now(),
      body: { name: `${name} ${String(n).padStart(3, "0")}` },
      label: String(n),
      sent: false,
      status: "pending",
      attempts: 0,
      nextAttemptAt: 0,
      problem: null,
    }));
    await new Promise<void>((resolve, reject) => {
      const open = indexedDB.open("vorpal-queue", 1);
      open.onerror = () => {
        reject(new Error("idb"));
      };
      open.onsuccess = () => {
        const transaction = open.result.transaction("queue", "readwrite");
        transaction.objectStore("queue").put({ schema: 1, operations, lease: null }, "state");
        transaction.oncomplete = () => {
          open.result.close();
          resolve();
        };
      };
    });
  }, prefix);
  const start = Date.now();
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await expect
    .poll(
      () =>
        page.evaluate(
          () =>
            new Promise<number>((resolve) => {
              const open = indexedDB.open("vorpal-queue", 1);
              open.onsuccess = () => {
                const request = open.result.transaction("queue").objectStore("queue").get("state");
                request.onsuccess = () => {
                  open.result.close();
                  resolve((request.result as { operations: unknown[] }).operations.length);
                };
              };
            }),
        ),
      { timeout: 30_000 },
    )
    .toBe(0);
  const seconds = (Date.now() - start) / 1000;
  console.log(`J2 : 100 opérations en ${seconds.toFixed(1)} s`);
  expect(seconds).toBeLessThan(30);
});
