import { expect, test, type Page } from "@playwright/test";

import { resetE2eDatabase } from "../global-setup";
import { expectHome, fr, signIn, switchCompany } from "../support";

const { ventes } = fr;

async function expectNoPageScroll(page: Page): Promise<void> {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
}

async function open(page: Page, screen: "customers" | "invoices" | "payments" | "unpaid"): Promise<void> {
  await page.getByRole("button", { name: fr.shell.nav.open }).click();
  await page.getByRole("dialog").getByRole("link", { name: ventes[screen].title, exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: ventes[screen].title, exact: true })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await expectNoPageScroll(page);
}

test.beforeEach(() => {
  resetE2eDatabase();
});

test("mobile : les quatre écrans Ventes dans deux entreprises, sans défilement horizontal", async ({ page }) => {
  await signIn(page, "ventes-iso");
  await page.getByRole("button", { name: "Ouvrir Acme Logistique" }).click();
  await expectHome(page);
  for (const company of ["Acme Logistique", "Beta Services"]) {
    if (company === "Beta Services") {
      await switchCompany(page, company);
      await expectHome(page);
    }
    for (const screen of ["customers", "invoices", "payments", "unpaid"] as const) {
      await open(page, screen);
    }
  }
});
