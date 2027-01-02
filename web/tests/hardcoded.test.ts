import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { sourceFiles, WEB } from "./files";
import { scanCss, scanSource } from "./hardcoded/scan";

/** Seuls fichiers non analysés : les traductions et les fichiers générés. */
const EXCLUDED = [
  "src/api/schema.d.ts",
  "src/design/tailwind-theme.css",
  "src/design/tokens.css",
  "src/i18n/locales/en.ts",
  "src/i18n/locales/fr.ts",
];

const rules = (code: string) => scanSource("exemple.tsx", code).map((v) => v.rule);

describe("aucune chaîne écrite en dur", () => {
  const files = sourceFiles();

  it("les exclusions désignent des fichiers existants", () => {
    const paths = files.map((file) => file.path);
    expect(EXCLUDED.filter((path) => !paths.includes(path))).toEqual([]);
  });

  it("le code source est propre", () => {
    const translations = /^src\/i18n\/locales\/(?:ventes|accounting|achats|dgi|stock|imports|tresorerie)(\.[a-z-]+)?\.(fr|en)\.ts$/;
    const scanned = files.filter((file) => !EXCLUDED.includes(file.path) && !translations.test(file.path));
    expect(scanned.length).toBeGreaterThan(15);
    const violations = scanned.flatMap((file) =>
      file.path.endsWith(".css")
        ? scanCss(file.path, file.content)
        : scanSource(file.path, file.content),
    );
    expect(violations).toEqual([]);
  });

  it("index.html ne contient que le nom de marque", () => {
    const html = readFileSync(join(WEB, "index.html"), "utf8");
    const text = html
      .replace(/<!doctype[^>]*>/i, "")
      .replace(/<[^>]+>/g, " ")
      .trim();
    expect(text).toBe("Vorpal");
    expect(html).not.toMatch(/\s(?:title|alt|placeholder|aria-label)=/);
  });
});

describe("le détecteur échoue sur des exemples fautifs", () => {
  it.each([
    ["texte JSX", "const A = () => <p>Bonjour</p>;", "jsx-text"],
    ["texte en minuscules", "const A = () => <p>total</p>;", "jsx-text"],
    ["texte entre entités", "const A = () => <p>&nbsp;Total&nbsp;</p>;", "jsx-text"],
    ["chaîne en enfant", 'const A = () => <p>{"total"}</p>;', "jsx-child"],
    ["ternaire", 'const A = ({ x }) => <p>{x ? "oui" : null}</p>;', "jsx-child"],
    ["gabarit", "const A = ({ n }) => <p>{`${n} lignes`}</p>;", "jsx-child"],
    ["cn en enfant", 'const A = () => <p>{cn("total")}</p>;', "jsx-child"],
    ["aria-label", 'const A = () => <button aria-label="fermer" />;', "jsx-attribute"],
    ["placeholder", 'const A = () => <input placeholder={"recherche"} />;', "jsx-attribute"],
    ["prop maison", 'const A = () => <Field label="montant" />;', "jsx-attribute"],
    ["variable", 'const label = "Enregistrer"; const A = () => <p>{label}</p>;', "literal"],
    ["accent", 'const labels = { paid: "payée" };', "literal"],
    ["phrase", 'const message = "session expired";', "literal"],
    ["erreur", 'throw new Error("Impossible de charger");', "literal"],
    ["gestionnaire bavard", 'const A = () => <b onClick={() => setError("Échec")} />;', "literal"],
    ["appel avec phrase", 'const A = () => <Field error={champ("Champ requis")} />;', "literal"],
    ["appel en enfant avec phrase", 'const A = () => <p>{libelle("Total général")}</p>;', "literal"],
    ["repli de t", 't("a.b", { defaultValue: "Bonjour" });', "literal"],
  ])("%s", (_name, code, rule) => {
    expect(rules(code)).toContain(rule);
  });

  it("refuse un texte posé par CSS", () => {
    expect(scanCss("a.css", '.x::after { content: "Obligatoire"; }')).toHaveLength(1);
    expect(scanCss("a.css", '.x::after { content: "!"; align-content: center; }')).toEqual([]);
  });

  it.each([
    ["traduction", 'const A = () => <p>{t("demo.title")}</p>;'],
    ["clé construite", "const A = ({ k }) => <p>{t(`language.${k}`)}</p>;"],
    ["ternaire de clés", 'const A = ({ x }) => <p>{t(x ? "a.b" : "a.c")}</p>;'],
    ["classes", 'const A = ({ x }) => <p className={cn("flex gap-2", x && "Bold")} />;'],
    ["import et type", 'import x from "./Xyz"; type T = "Brouillon"; export type { T };'],
    ["comparaison", 'const ok = name === "Escape";'],
    ["identifiant en argument", 'const A = () => <Field error={champ("identifier")} />;'],
    ["gestionnaire", 'const A = () => <button onClick={() => go("/accueil")} />;'],
  ])("accepte : %s", (_name, code) => {
    expect(rules(code)).toEqual([]);
  });
});
