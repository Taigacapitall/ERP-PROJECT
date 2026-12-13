import { expect, test, type BrowserContext } from "@playwright/test";

import { en } from "../src/i18n/locales/en";

import { expectHome, fillCredentials, fr, signIn, signInWithEnter, totpCode, user } from "./support";

// Chaque cas utilise SON compte de développement. Le blocage (qui bloque aussi l'adresse pendant une minute) est
// le DERNIER test ; le script de données le remet à zéro avant chaque exécution.

test.describe("parcours d'authentification (navigateur → API réelle)", () => {
  test("connexion : session ouverte, cookie protégé, rien de secret dans le stockage", async ({ page, context }) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await signIn(page, "admin");
    await expectHome(page);
    await expect(page.getByText(user("admin").email)).toBeVisible();
    await expect(page.getByText("Acme Logistique")).toBeVisible();

    const cookies = await context.cookies();
    const session = cookies.find((cookie) => cookie.name.startsWith("__Host-"));
    expect(session, "cookie de session __Host-").toBeDefined();
    expect(session).toMatchObject({ httpOnly: true, secure: true, path: "/" });
    expect(await page.evaluate(() => document.cookie)).toBe("");

    const storage = await page.evaluate(() =>
      JSON.stringify(Object.fromEntries([...Object.entries(localStorage), ...Object.entries(sessionStorage)])),
    );
    expect(storage).not.toContain(user("admin").password);
    expect(storage).not.toContain(session?.value ?? "valeur-introuvable");
    expect(Object.keys(JSON.parse(storage) as object)).toEqual(["vorpal.lang"]); // préférence de langue seulement
    expect(errors).toEqual([]);
  });

  test("rechargement : la session et le jeton CSRF sont retrouvés (la déconnexion marche ensuite)", async ({ page }) => {
    await signIn(page, "rechargement");
    await expectHome(page);
    await page.reload();
    await expectHome(page);
    await page.getByRole("button", { name: fr.auth.home.signOut }).click();
    await expect(page.getByRole("heading", { name: fr.auth.login.title })).toBeVisible();
  });

  test("identifiants faux : même message pour un compte inconnu et un mot de passe faux", async ({ page }) => {
    await page.goto("/connexion");
    await fillCredentials(page, user("lecteur").email, "mauvais-mot-de-passe-1");
    const known = await page.getByRole("alert").innerText();
    await fillCredentials(page, "personne@dev.vorpal.test", "mauvais-mot-de-passe-1");
    await expect(page.getByRole("alert")).toContainText(fr.errors.codes.invalid_credentials);
    expect(known).toContain(fr.errors.codes.invalid_credentials);
    await expect(page.getByLabel(fr.auth.login.password, { exact: true })).toHaveValue("");
  });

  test("compte désactivé : message générique, rien n'indique que le compte existe", async ({ page }) => {
    await signIn(page, "desactive");
    await expect(page.getByRole("alert")).toContainText(fr.errors.codes.invalid_credentials);
  });

  test("second facteur : code valide", async ({ page }) => {
    const account = user("totp-valide");
    await signIn(page, "totp-valide");
    await expect(page.getByRole("heading", { name: fr.auth.totp.title })).toBeVisible();
    await page.getByLabel(fr.auth.totp.code).fill(totpCode(account.totp_secret ?? ""));
    await page.getByRole("button", { name: fr.auth.totp.submit }).click();
    await expectHome(page);
  });

  test("second facteur : code invalide, on reste sur l'étape", async ({ page }) => {
    await signIn(page, "totp-invalide");
    await expect(page.getByRole("heading", { name: fr.auth.totp.title })).toBeVisible();
    await page.getByLabel(fr.auth.totp.code).fill("000000");
    await page.getByRole("button", { name: fr.auth.totp.submit }).click();
    await expect(page.getByRole("alert")).toContainText(fr.errors.codes.totp_invalid);
    await expect(page.getByRole("heading", { name: fr.auth.totp.title })).toBeVisible();
  });

  test("deux entreprises : choix puis session dans l'entreprise choisie", async ({ page }) => {
    await signIn(page, "multi");
    await expect(page.getByRole("heading", { name: fr.auth.company.title })).toBeVisible();
    await page.getByRole("button", { name: "Ouvrir Beta Services" }).click();
    await expectHome(page);
    await expect(page.getByText("Beta Services")).toBeVisible();
    await expect(page.getByText("administrateur")).toBeVisible();
  });

  test("aucune entreprise : message clair", async ({ page }) => {
    await signIn(page, "sans-entreprise");
    await expect(page.getByText(fr.auth.company.none)).toBeVisible();
  });

  test("mot de passe temporaire : changement obligatoire puis reconnexion", async ({ page }) => {
    const account = user("temporaire");
    await signIn(page, "temporaire");
    await expect(page.getByRole("heading", { name: fr.auth.password.title })).toBeVisible();
    await page.goto("/");
    await expect(page.getByRole("heading", { name: fr.auth.password.title })).toBeVisible();

    const next = "Nouveau-Mot-De-Passe-2026!";
    await page.getByLabel(fr.auth.password.current, { exact: true }).fill(account.password);
    await page.getByLabel(fr.auth.password.next, { exact: true }).fill(next);
    await page.getByLabel(fr.auth.password.confirm, { exact: true }).fill(next);
    await page.getByRole("button", { name: fr.auth.password.submit }).click();
    await expect(page.getByText(fr.auth.notice.passwordChanged)).toBeVisible();

    await fillCredentials(page, account.email, next);
    await expectHome(page);
  });

  test("double authentification exigée sans facteur : écran bloquant", async ({ page }) => {
    await signIn(page, "proprietaire-acme");
    await expect(page.getByText(fr.auth.enroll.body)).toBeVisible();
    await page.goto("/");
    await expect(page.getByText(fr.auth.enroll.body)).toBeVisible();
  });

  test("déconnexion : la session est révoquée côté serveur", async ({ page }) => {
    await signIn(page, "deconnexion");
    await expectHome(page);
    await page.getByRole("button", { name: fr.auth.home.signOut }).click();
    await expect(page.getByRole("heading", { name: fr.auth.login.title })).toBeVisible();
    await page.goto("/");
    await expect(page).toHaveURL(/\/connexion$/);
    await page.goBack();
    await expect(page.getByRole("heading", { name: fr.auth.login.title })).toBeVisible();
  });

  test("envoi par la touche Entrée", async ({ page }) => {
    await signInWithEnter(page, "entree");
    await expectHome(page);
  });

  test("chemin retrouvé après la connexion ; une cible hostile mène à l'accueil", async ({ page }) => {
    await page.goto("/connexion?suite=%2Fdesign");
    const account = user("suite");
    await fillCredentials(page, account.email, account.password);
    await expect(page.getByRole("heading", { name: fr.demo.title })).toBeVisible();
    await expect(page).toHaveURL(/\/design$/);

    await page.context().clearCookies();
    await page.goto("/connexion?suite=%2F%2Fevil.test");
    await fillCredentials(page, account.email, account.password);
    await expectHome(page);
    await expect(page).toHaveURL(/127\.0\.0\.1:\d+\/$/);
  });

  async function revokeBehindTheBrowser(context: BrowserContext) {
    const saved = (await context.cookies()).find((cookie) => cookie.name.startsWith("__Host-"));
    expect(saved).toBeDefined();
    // Une autre fenêtre ferme la session ; ce navigateur garde son cookie, désormais périmé.
    const me = await context.request.get("/api/v1/auth/me");
    const csrf = ((await me.json()) as { csrf_token: string }).csrf_token;
    const logout = await context.request.post("/api/v1/auth/logout", { headers: { "X-CSRF-Token": csrf } });
    expect(logout.status()).toBe(204);
    await context.addCookies(saved ? [saved] : []);
  }

  test("session expirée en agissant dans la page : redirection unique avec le message", async ({ page, context }) => {
    await signIn(page, "expiration-action");
    await expect(page.getByRole("heading", { name: fr.auth.company.title })).toBeVisible();
    await revokeBehindTheBrowser(context);
    await page.getByRole("button", { name: "Ouvrir Acme Logistique" }).click();
    await expect(page).toHaveURL(/\/connexion$/);
    await expect(page.getByText(fr.auth.notice.expired)).toBeVisible();
  });

  test("session expirée au rechargement : retour à la connexion avec le message", async ({ page, context }) => {
    await signIn(page, "expiration");
    await expectHome(page);
    await revokeBehindTheBrowser(context);
    await page.reload();
    await expect(page).toHaveURL(/\/connexion$/);
    await expect(page.getByText(fr.auth.notice.expired)).toBeVisible();
  });

  test("langues : le choix FR/EN est mémorisé après rechargement", async ({ page }) => {
    await page.goto("/connexion");
    await page.getByRole("button", { name: en.language.en }).click();
    await expect(page.getByRole("heading", { name: en.auth.login.title })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("heading", { name: en.auth.login.title })).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
  });

  test("polices locales : aucune requête vers un service externe", async ({ page, baseURL }) => {
    const external: string[] = [];
    page.on("request", (request) => {
      if (!request.url().startsWith(baseURL ?? "") && !request.url().startsWith("data:")) {
        external.push(request.url());
      }
    });
    await page.goto("/connexion");
    await expect(page.getByRole("heading", { name: fr.auth.login.title })).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    expect(external).toEqual([]);
  });

  // Dernier : bloque le compte ET l'adresse pendant une minute.
  test("blocage après cinq échecs : délai affiché, bouton désactivé", async ({ page }) => {
    const account = user("blocage");
    await page.goto("/connexion");
    for (let attempt = 0; attempt < 5; attempt += 1) {
      await fillCredentials(page, account.email, "mauvais-mot-de-passe-1");
      await expect(page.getByRole("alert")).toContainText(fr.errors.codes.invalid_credentials);
    }
    await fillCredentials(page, account.email, account.password);
    await expect(page.getByText(/Trop de tentatives/).first()).toBeVisible();
    await expect(page.getByRole("timer")).toBeVisible();
    await expect(page.getByRole("button", { name: fr.auth.login.submit })).toBeDisabled();
  });
});
