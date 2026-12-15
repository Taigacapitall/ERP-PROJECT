import { expect, test } from "@playwright/test";

import { fillCredentials, fr, user } from "./support";
import { resetE2eDatabase } from "./global-setup";

// DERNIER fichier du parcours (l'ordre des fichiers est alphabétique, ce nom le place en dernier) : cinq échecs
// bloquent aussi l'ADRESSE pendant une minute, ce qui empêcherait toute connexion de test qui suivrait. Tout
// nouveau fichier de parcours doit donc se trier AVANT celui-ci. Le script de données remet le blocage à zéro
// avant chaque exécution.

test.describe("blocage par adresse", () => {
  test.beforeEach(() => {
    resetE2eDatabase();
  });

  test("blocage après cinq échecs : délai affiché, bouton désactivé", async ({ page }) => {
    const account = user("blocage");
    await page.goto("/connexion");
    for (let failures = 0; failures < 5; ) {
      await fillCredentials(page, account.email, "mauvais-mot-de-passe-1");
      const alert = page.getByRole("alert");
      await expect(alert).toBeVisible();
      const text = await alert.innerText();
      if (text.includes(fr.errors.codes.invalid_credentials)) {
        failures += 1;
      } else {
        await expect(page.getByText(/Trop de tentatives/).first()).toBeVisible();
        await page.waitForTimeout(3_000);
      }
    }
    await fillCredentials(page, account.email, account.password);
    await expect(page.getByText(/Trop de tentatives/).first()).toBeVisible();
    await expect(page.getByRole("timer")).toBeVisible();
    await expect(page.getByRole("button", { name: fr.auth.login.submit })).toBeDisabled();
  });
});
