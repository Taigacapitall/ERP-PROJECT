import { expect, test } from "@playwright/test";

import { fillCredentials, fr, user } from "./support";

// DERNIER fichier du parcours (l'ordre des fichiers est alphabétique, ce nom le place en dernier) : cinq échecs
// bloquent aussi l'ADRESSE pendant une minute, ce qui empêcherait toute connexion de test qui suivrait. Tout
// nouveau fichier de parcours doit donc se trier AVANT celui-ci. Le script de données remet le blocage à zéro
// avant chaque exécution.

test.describe("blocage par adresse", () => {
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
