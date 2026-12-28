import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

import { resetE2eDatabase } from "./global-setup";
import { expectHome, fr, signIn } from "./support";

// Tableau de bord (F3) : navigateur → serveur web → API réelle → PostgreSQL. Sans worker, les chiffres
// sont « en cours de calcul » : aucun montant ne doit être inventé.

test.beforeEach(() => {
  resetE2eDatabase();
});

test("entreprise avec Ventes : état réel, aucune valeur fictive, clavier, accessibilité", async ({ page }) => {
  await signIn(page, "coq-accueil");
  await expectHome(page);
  await expect(page.getByRole("heading", { name: fr.dashboard.sales })).toBeVisible();
  const response = await page.request.get("/api/v1/dashboard?period=annee");
  expect(response.status()).toBe(200);
  const body = (await response.json()) as { entreprise: string; ventes: { etat: string } };
  expect(body.entreprise).toBe("acme");
  expect(["en_calcul", "disponible"]).toContain(body.ventes.etat);

  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
  expect(results.violations).toEqual([]);

  const year = page.getByRole("button", { name: fr.dashboard.periods.annee });
  await year.focus();
  await year.press("Enter");
  await expect(year).toHaveAttribute("aria-pressed", "true");

  await page.setViewportSize({ width: 390, height: 844 });
  // La coquille passe au tiroir après un rendu React : mesurer avant donne la largeur de l'ancienne mise en page.
  await expect(page.getByRole("navigation")).toHaveCount(0);
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth))
    .toBeLessThanOrEqual(0);
});

test("entreprise sans Ventes : « non disponible », sans montant", async ({ page }) => {
  await signIn(page, "coq-api-sans-ventes");
  await expectHome(page);
  await expect(page.getByText(fr.dashboard.unavailable)).toBeVisible();
  await expect(page.locator("main")).not.toContainText(/USD|CDF|\$/);
});

test("sans session : 401", async ({ request }) => {
  expect((await request.get("/api/v1/dashboard")).status()).toBe(401);
});
