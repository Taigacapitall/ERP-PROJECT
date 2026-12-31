// H4 : import complet, navigateur → API réelle → PostgreSQL → worker réel. Échec partiel puis reprise, clavier, axe.
import { execFileSync } from "node:child_process";
import { resolve } from "node:path";

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { resetE2eDatabase } from "./global-setup";
import { expectHome, fr, signIn } from "./support";

const t = fr.imports;

test.beforeEach(() => {
  resetE2eDatabase();
});

/** Un passage du worker : exécute les tâches échues puis s'arrête (le test choisit QUAND l'import a lieu). */
function runWorker(): void {
  execFileSync(process.env.VORPAL_PYTHON ?? "python", ["-m", "vorpal.plateforme.jobs", "run", "--once", "--no-scheduler"], {
    cwd: resolve(import.meta.dirname, "..", ".."),
    stdio: ["ignore", "ignore", "inherit"],
  });
}

async function items(page: Page) {
  const me = (await (await page.request.get("/api/v1/auth/me")).json()) as { csrf_token: string };
  const send = async (method: "POST" | "PATCH", data: unknown) => {
    const response = await page.request.fetch("/api/v1/stock/items", {
      method,
      data,
      headers: { "X-CSRF-Token": me.csrf_token, "Idempotency-Key": crypto.randomUUID() },
    });
    expect(response.ok(), await response.text()).toBeTruthy();
  };
  return {
    create: (code: string, name: string) => send("POST", { code, name, unit: "u" }),
    rename: (code: string, name: string) => send("PATCH", { code, name }),
  };
}

async function upload(page: Page, mode: "add_only" | "update", rows: readonly string[]) {
  await page.getByLabel(t.new.template).selectOption("articles");
  await page.getByLabel(t.new.mode).selectOption(mode);
  await page.getByLabel(t.new.file).setInputFiles({
    name: "articles.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(["code;designation;unite", ...rows].join("\n"), "utf8"),
  });
}

async function accessible(page: Page): Promise<void> {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(violations).toEqual([]);
}

test("aperçu, confirmation, échec partiel, rapports puis reprise", async ({ page }) => {
  const suffix = String(Date.now()).slice(-7);
  const [a, b, c] = [`IMA-${suffix}`, `IMB-${suffix}`, `IMC-${suffix}`];
  await signIn(page, "import-parcours");
  await expectHome(page);
  const api = await items(page);
  await api.create(a, "Ancien nom");

  await page.getByRole("navigation", { name: fr.shell.nav.label }).locator('a[href="/imports"]').click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(t.title);
  await accessible(page);

  await page.getByLabel(t.new.template).selectOption("articles");
  const template = page.waitForEvent("download");
  await page.getByRole("button", { name: t.new.download }).click();
  expect((await template).suggestedFilename()).toBe("articles_fr.xlsx");

  await upload(page, "update", [`${a};Nouveau nom;u`, `${b};Article B;u`, `${c};Article C;u`, `${suffix}X;;u`]);
  await expect(page.getByRole("button", { name: t.columns.prepare })).toBeEnabled();
  await accessible(page);
  await page.getByRole("button", { name: t.columns.prepare }).click();

  const preview = page.getByRole("table", { name: t.preview.lines });
  await expect(preview.getByRole("row")).toHaveCount(5);
  await expect(preview).toContainText("« Ancien nom » devient « Nouveau nom »");
  await expect(preview).toContainText(t.problems.required);
  await accessible(page);
  const report = page.waitForEvent("download");
  await page.getByRole("button", { name: t.preview.report }).click();
  expect((await report).suggestedFilename()).toMatch(/^rapport_import_.+\.csv$/);

  await page.getByRole("button", { name: t.preview.confirm.replace("{{count}}", "3") }).click();
  await page.getByRole("dialog").getByRole("button", { name: t.preview.confirmAction }).click();
  await expect(page.getByText(t.execution.queued)).toBeVisible();

  // Quelqu'un modifie l'article A entre l'aperçu et l'exécution : sa ligne est en conflit, les autres passent.
  await api.rename(a, "Modifié entre-temps");
  runWorker();
  await page.getByRole("button", { name: t.execution.refresh }).click();
  await expect(page.getByText(t.execution.partial)).toBeVisible();
  const results = page.getByRole("table", { name: t.execution.lines });
  await expect(results.getByRole("row").filter({ hasText: a })).toContainText(t.reasons.changed_since_preview);
  await expect(results.getByRole("row").filter({ hasText: b })).toContainText(t.results.done);
  await accessible(page);
  const csv = page.waitForEvent("download");
  await page.getByRole("button", { name: t.execution.report }).click();
  expect((await csv).suggestedFilename()).toMatch(/^resultats_import_.+\.csv$/);

  // La cause disparaît (l'article retrouve l'état de l'aperçu) : la reprise n'écrit que la ligne restante.
  await api.rename(a, "Ancien nom");
  await page.reload();
  await page.getByRole("button", { name: t.execution.resume }).click();
  await expect(page.getByText(t.execution.queued).or(page.getByText(t.execution.running))).toBeVisible();
  runWorker();
  await page.getByRole("button", { name: t.execution.refresh }).click();
  await expect(page.getByText(t.execution.succeeded)).toBeVisible();

  const mine: [string, string][] = [];
  let cursor: string | null = null;
  do {
    const query: string = cursor === null ? "" : `&cursor=${encodeURIComponent(cursor)}`;
    const response = await page.request.get(`/api/v1/stock/items?limit=100${query}`);
    expect(response.ok(), await response.text()).toBeTruthy();
    const found = (await response.json()) as { items: { code: string; name: string }[]; next_cursor: string | null };
    mine.push(...found.items.filter((item) => item.code.endsWith(suffix)).map((item): [string, string] => [item.code, item.name]));
    cursor = found.next_cursor;
  } while (cursor !== null);
  expect(mine.sort()).toEqual([[a, "Nouveau nom"], [b, "Article B"], [c, "Article C"]]);
});

test("clavier seul : préparer, confirmer au dialogue, focus rendu, puis annuler", async ({ page }) => {
  const code = `IMK-${String(Date.now()).slice(-7)}`;
  await signIn(page, "import-clavier");
  await expectHome(page);
  await page.goto("/imports");
  await upload(page, "add_only", [`${code};Clavier;u`]);
  const prepare = page.getByRole("button", { name: t.columns.prepare });
  await expect(prepare).toBeEnabled();
  await prepare.focus();
  await page.keyboard.press("Enter");

  const confirm = page.getByRole("button", { name: t.preview.confirm.replace("{{count}}", "1") });
  await expect(confirm).toBeVisible();
  await expect(page.getByRole("heading", { level: 2 })).toBeFocused();
  await confirm.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(confirm).toBeFocused();

  const cancel = page.getByRole("button", { name: t.preview.cancel });
  await cancel.focus();
  await page.keyboard.press("Enter");
  await page.getByRole("dialog").getByRole("button", { name: t.preview.cancel }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText(t.batch.cancelled)).toBeVisible();
});

test("hors ligne : les actions sont désactivées", async ({ page, context }) => {
  await signIn(page, "import-clavier");
  await expectHome(page);
  await page.goto("/imports");
  const file = page.getByLabel(t.new.file);
  await expect(file).toBeEnabled();
  await context.setOffline(true);
  await expect(page.getByText(t.offline)).toBeVisible();
  await expect(file).toBeDisabled();
  await context.setOffline(false);
  await expect(file).toBeEnabled();
});
