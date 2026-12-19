import { readdirSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";

import ts from "typescript";
import { describe, expect, it } from "vitest";

const ROOT = resolve(import.meta.dirname, "../../../src/components/data-table");
const EDIT = join(ROOT, "edit");
const files = readdirSync(EDIT).map((name) => join(EDIT, name));
const code = (file: string) => ts.transpileModule(readFileSync(file, "utf8"), { compilerOptions: { removeComments: true, target: ts.ScriptTarget.ES2023 } }).outputText;

describe("12-13. structure : aucune dépendance, aucune API de presse-papiers asynchrone", () => {
  it("edit/ n'importe que du code du dépôt, React, i18next et Radix Dialog (déjà présents)", () => {
    const allowed = new Set(["react", "react-i18next", "@radix-ui/react-dialog"]);
    const outside = files.flatMap((file) =>
      ts
        .preProcessFile(readFileSync(file, "utf8"), true, true)
        .importedFiles.map((imported) => imported.fileName)
        .filter((name) => !name.startsWith(".") && !name.startsWith("@/") && !allowed.has(name)),
    );
    expect(outside).toEqual([]);
  });

  it("aucun navigator.clipboard dans le composant (événements DOM copy / paste seulement)", () => {
    const all = [...files, ...readdirSync(join(ROOT, "grid")).map((name) => join(ROOT, "grid", name)), join(ROOT, "DataTable.tsx")];
    for (const file of all) expect(code(file), file).not.toMatch(/navigator\s*\.\s*clipboard|execCommand/);
  });

  it("les modules de logique d'E7c n'emploient ni DOM, ni flottant", () => {
    for (const name of ["value.ts", "range.ts", "paste.ts", "commit.ts", "clipboard.ts", "types.ts"]) {
      const text = code(join(EDIT, name));
      expect(text, name).not.toMatch(/\b(?:window|document|navigator|localStorage)\b/);
      expect(text, name).not.toMatch(/\bparseFloat\b|\bNumber\(|\bcontenteditable\b/i);
    }
  });

  it("l'éditeur est un vrai input ou select, jamais contenteditable", () => {
    expect(code(join(EDIT, "CellEditor.tsx"))).not.toMatch(/contentEditable/i);
  });

  it("le noyau d'E7a ne dépend pas d'edit/", () => {
    for (const name of readdirSync(join(ROOT, "core"))) expect(readFileSync(join(ROOT, "core", name), "utf8")).not.toMatch(/\.\.\/edit|\.\.\/grid/);
  });
});
