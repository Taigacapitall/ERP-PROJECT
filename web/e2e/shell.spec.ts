import { expect, test } from "@playwright/test";

import { en } from "../src/i18n/locales/en";
import { resetE2eDatabase } from "./global-setup";

import {
  expectCompany,
  expectHome,
  fr,
  openProfileMenu,
  returnToTab,
  signIn,
  signOutViaMenu,
  switchCompany,
} from "./support";

// Coquille applicative (E3) : navigateur → serveur web → API réelle → PostgreSQL. Chaque cas a SON compte
// (`coq-*`) : le script de données les remet à zéro avant chaque exécution.

interface Navigation {
  readonly entreprise: string;
  readonly modules: readonly { readonly id: string; readonly items: readonly { readonly route: string }[] }[];
}

test.beforeEach(() => {
  resetE2eDatabase();
});

test.describe("route de navigation (API réelle)", () => {
  test("administrateur d'une entreprise avec Ventes : toutes les entrées, dans les deux langues", async ({ page }) => {
    await signIn(page, "coq-api-ventes");
    await expectHome(page);
    const response = await page.request.get("/api/v1/navigation");
    expect(response.status()).toBe(200);
    expect(response.headers()["cache-control"]).toContain("no-store");
    const body = (await response.json()) as Navigation & {
      modules: { label: { fr: string; en: string } }[];
    };
    expect(body.entreprise).toBe("acme");
    expect(body.modules.map((m) => m.id)).toEqual(["ventes", "achats", "stock", "tresorerie", "comptabilite", "dgi"]);
    expect(body.modules[0]?.items.map((i) => i.route)).toEqual([
      "/ventes/clients",
      "/ventes/devis",
      "/ventes/commandes",
      "/ventes/factures",
      "/ventes/paiements",
      "/ventes/impayes",
    ]);
    expect(body.modules[1]?.items.map((i) => i.route)).toEqual([
      "/achats/fournisseurs",
      "/achats/commandes",
      "/achats/factures",
      "/achats/dettes",
    ]);
    expect(body.modules[2]?.items.map((i) => i.route)).toEqual([
      "/stock/articles",
      "/stock/mouvements",
      "/stock/inventaires",
      "/stock/alertes",
    ]);
    expect(body.modules[3]?.items.map((i) => i.route)).toEqual([
      "/tresorerie/comptes",
      "/tresorerie/mouvements",
      "/tresorerie/fournisseurs",
    ]);
    expect(body.modules[4]?.items.map((i) => i.route)).toEqual([
      "/comptabilite/ecritures",
      "/comptabilite/etats",
      "/comptabilite/parametrage",
    ]);
    expect(body.modules[0]?.label).toEqual({ fr: "Ventes", en: "Sales" });
  });

  test("entreprise SANS Ventes : seulement le Stock", async ({ page }) => {
    await signIn(page, "coq-api-sans-ventes");
    await expectHome(page);
    const body = (await (await page.request.get("/api/v1/navigation")).json()) as Navigation;
    expect(body.entreprise).toBe("gamma");
    expect(body.modules.map((m) => m.id)).toEqual(["stock"]);
  });

  test("rôle sans droit de consultation de Ventes : aucune entrée", async ({ page }) => {
    await signIn(page, "coq-api-acheteur");
    await expectHome(page);
    const body = (await (await page.request.get("/api/v1/navigation")).json()) as Navigation;
    expect(body.entreprise).toBe("acme");
    expect(body.modules.map((m) => m.id)).toEqual(["achats", "stock"]); // I1 et I2
  });

  test("sans session : 401, rien n'est exposé", async ({ request }) => {
    const response = await request.get("/api/v1/navigation");
    expect(response.status()).toBe(401);
    expect(await response.text()).not.toContain("ventes");
  });
});

test.describe("coquille", () => {
  test("le serveur propose Ventes : seuls les écrans écrits sont offerts", async ({ page }) => {
    const served = page.waitForResponse((response) => response.url().endsWith("/api/v1/navigation"));
    await signIn(page, "coq-accueil");
    await expectHome(page);
    const body = (await (await served).json()) as Navigation;
    expect(body.modules.map((m) => m.id)).toEqual(["ventes", "achats", "stock", "tresorerie", "comptabilite", "dgi"]); // le serveur l'offre...
    const navigation = page.getByRole("navigation", { name: fr.shell.nav.label });
    await expect(navigation.getByRole("link", { name: fr.shell.nav.home })).toHaveAttribute("aria-current", "page");
    await expect(navigation.getByRole("link")).toHaveCount(21); // ...la coquille ne montre rien qui mène nulle part
    await expect(navigation.locator('a[href="/ventes/clients"]')).toBeVisible();
    await expect(navigation.locator('a[href="/ventes/factures"]')).toBeVisible();
    await expect(navigation.locator('a[href="/ventes/paiements"]')).toBeVisible();
    await expect(navigation.locator('a[href="/ventes/impayes"]')).toBeVisible();
    for (const route of ["/stock/articles", "/stock/mouvements", "/stock/inventaires", "/stock/alertes"]) {
      await expect(navigation.locator(`a[href="${route}"]`)).toBeVisible();
    }
    for (const route of ["/tresorerie/comptes", "/tresorerie/mouvements", "/tresorerie/fournisseurs"]) {
      await expect(navigation.locator(`a[href="${route}"]`)).toBeVisible();
    }
    await expect(navigation.locator('a[href="/comptabilite/ecritures"]')).toBeVisible();
    await expect(navigation.locator('a[href="/comptabilite/etats"]')).toBeVisible();
    await expect(navigation.locator('a[href="/comptabilite/parametrage"]')).toBeVisible();
    await expect(navigation.locator('a[href="/dgi/certification"]')).toBeVisible();
    await expect(navigation.locator('a[href="/achats/dettes"]')).toBeVisible();
    await expect(navigation.locator('a[href="/imports"]')).toBeVisible(); // H4 : droit plateforme.import
    await expect(navigation.getByText("Ventes", { exact: true })).toBeVisible();
  });

  test("titre de l'onglet, titre de page, rôle traduit, aucune requête hors du domaine", async ({ page }) => {
    const foreign: string[] = [];
    page.on("request", (request) => {
      const url = new URL(request.url());
      if (!["127.0.0.1", "localhost"].includes(url.hostname) && url.protocol.startsWith("http")) {
        foreign.push(request.url());
      }
    });
    await signIn(page, "coq-titre");
    await expectHome(page);
    await expect(page).toHaveTitle(`${fr.shell.home.title} · Acme Logistique · ${fr.app.title}`);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(fr.shell.home.title);
    await openProfileMenu(page);
    await expect(page.getByText(`Rôle : ${fr.shell.roles.administrateur}`)).toBeVisible();
    await expect(page.locator("body")).not.toContainText("administrateur");
    expect(foreign).toEqual([]);
  });

  test("changement d'entreprise : nom, rôle, navigation et session suivent, rien de l'ancienne ne reste", async ({ page }) => {
    await signIn(page, "coq-bascule");
    await expect(page.getByRole("heading", { name: fr.auth.company.title })).toBeVisible();
    await page.getByRole("button", { name: "Ouvrir Acme Logistique" }).click();
    await expectHome(page);
    await expectCompany(page, "Acme Logistique");
    const acme = (await (await page.request.get("/api/v1/navigation")).json()) as Navigation;
    expect(acme.modules.map((m) => m.id)).toEqual(["ventes", "achats", "stock", "tresorerie", "comptabilite", "dgi"]);

    const served = page.waitForResponse((response) => response.url().endsWith("/api/v1/navigation"));
    await switchCompany(page, "Gamma Négoce");
    await expectCompany(page, "Gamma Négoce");
    const gamma = (await (await served).json()) as Navigation;
    expect(gamma.entreprise).toBe("gamma");
    expect(gamma.modules.map((m) => m.id)).toEqual(["stock"]);
    await expect(page).toHaveTitle(/Gamma Négoce/);
    await openProfileMenu(page);
    await expect(page.getByText(`Rôle : ${fr.shell.roles.comptable}`)).toBeVisible();
    await page.keyboard.press("Escape");

    // La session serveur a bien changé : un rechargement reste dans la nouvelle entreprise.
    await page.reload();
    await expectCompany(page, "Gamma Négoce");
    expect(((await (await page.request.get("/api/v1/navigation")).json()) as Navigation).entreprise).toBe("gamma");
    // Et l'écriture suivante (déconnexion) passe : le jeton CSRF a été renouvelé.
    await signOutViaMenu(page);
    await expect(page.getByRole("heading", { name: fr.auth.login.title })).toBeVisible();
  });

  test("deux onglets : l'autre onglet se resynchronise à son retour au premier plan", async ({ page, context }) => {
    await signIn(page, "coq-onglets");
    await page.getByRole("button", { name: "Ouvrir Acme Logistique" }).click();
    await expectHome(page);

    const second = await context.newPage();
    await second.goto("/");
    await expectHome(second);
    await expectCompany(second, "Acme Logistique");

    await switchCompany(page, "Beta Services"); // dans le premier onglet : le cookie est partagé
    await expectCompany(page, "Beta Services");

    await returnToTab(second);
    await expectCompany(second, "Beta Services"); // resynchronisé sans rechargement
    await openProfileMenu(second);
    await expect(second.getByText(`Rôle : ${fr.shell.roles.administrateur}`)).toBeVisible();
    await second.keyboard.press("Escape");
    // Son jeton CSRF est neuf : la déconnexion depuis ce deuxième onglet réussit.
    await signOutViaMenu(second);
    await expect(second.getByRole("heading", { name: fr.auth.login.title })).toBeVisible();
  });

  test("session fermée ailleurs : le retour au premier plan renvoie à la connexion", async ({ page, context }) => {
    await signIn(page, "coq-expiration");
    await expectHome(page);
    await context.clearCookies(); // comme une déconnexion faite dans un autre onglet
    await returnToTab(page);
    await expect(page.getByRole("heading", { name: fr.auth.login.title })).toBeVisible();
  });

  test("déconnexion par le menu du profil ; le retour arrière ne montre plus la coquille", async ({ page }) => {
    await signIn(page, "coq-deconnexion");
    await expectHome(page);
    await signOutViaMenu(page);
    await expect(page.getByRole("heading", { name: fr.auth.login.title })).toBeVisible();
    await page.goto("/"); // adresse protégée sans session : retour à la connexion
    await expect(page).toHaveURL(/\/connexion$/);
    await page.goBack();
    await expect(page.getByRole("heading", { name: fr.auth.login.title })).toBeVisible();
    await expect(page.getByRole("navigation", { name: fr.shell.nav.label })).toHaveCount(0);
  });

  test("langue : tout bascule en anglais et le choix survit au rechargement", async ({ page }) => {
    await signIn(page, "coq-langue");
    await expectHome(page);
    await page.getByRole("button", { name: "English" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(en.shell.home.title);
    await expect(page).toHaveTitle(`${en.shell.home.title} · Acme Logistique · ${en.app.title}`);
    await expect(page.getByRole("navigation", { name: en.shell.nav.label })).toBeVisible();
    await openProfileMenu(page);
    await expect(page.getByText(`Role: ${en.shell.roles.lecteur}`)).toBeVisible();
    await page.keyboard.press("Escape");
    await page.reload();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(en.shell.home.title);
  });

  test("clavier : lien d'évitement, menus ouverts et fermés sans souris, focus rendu", async ({ page }) => {
    await signIn(page, "coq-clavier");
    await page.getByRole("button", { name: "Ouvrir Acme Logistique" }).click();
    await expectHome(page);
    await page.locator("body").press("Tab");
    const skip = page.getByRole("link", { name: fr.shell.skip });
    await expect(skip).toBeFocused();
    await expect(skip).toBeVisible();
    await skip.press("Enter");
    await expect(page.locator("main")).toBeFocused();

    const selector = page.getByRole("button", { name: /^Entreprise : / });
    await selector.focus();
    await selector.press("Enter");
    await expect(page.getByRole("menu")).toBeVisible();
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("Escape");
    await expect(page.getByRole("menu")).toHaveCount(0);
    await expect(selector).toBeFocused();

    const profile = page.getByRole("button", { name: /^Profil : / });
    await profile.focus();
    await profile.press("Enter");
    await expect(page.getByRole("menuitem", { name: fr.shell.profile.signOut })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(profile).toBeFocused();
  });

  test("écran étroit : tiroir, aucun défilement horizontal, contrôles accessibles", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await signIn(page, "coq-etroit");
    await expectHome(page);
    await expect(page.getByRole("navigation")).toHaveCount(0);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);
    await expectCompany(page, "Acme Logistique");
    await expect(page.getByRole("button", { name: /^Profil : / })).toBeVisible();

    await page.getByRole("button", { name: fr.shell.nav.open }).click();
    const drawer = page.getByRole("dialog", { name: fr.shell.nav.label });
    await expect(drawer).toBeVisible();
    await expect(drawer.getByRole("link", { name: fr.shell.nav.home })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(drawer).toHaveCount(0);
    await expect(page.getByRole("button", { name: fr.shell.nav.open })).toBeFocused();

    await page.setViewportSize({ width: 1280, height: 800 }); // retour sur grand écran : barre latérale fixe
    await expect(page.getByRole("navigation", { name: fr.shell.nav.label })).toBeVisible();
    await expect(page.getByRole("button", { name: fr.shell.nav.open })).toHaveCount(0);
  });

  test("connexion : « Connexion perdue » hors ligne, « En ligne » au retour", async ({ page, context }) => {
    await signIn(page, "coq-hors-ligne");
    await expectHome(page);
    await expect(page.getByText(fr.shell.connection.online)).toBeVisible();
    await context.setOffline(true);
    await expect(page.getByText(fr.shell.connection.offline)).toBeVisible();
    await context.setOffline(false);
    await expect(page.getByText(fr.shell.connection.online)).toBeVisible();
  });
});
