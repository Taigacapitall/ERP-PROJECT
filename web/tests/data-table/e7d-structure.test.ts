// E7d : garde-fous de structure. Les modules « purs » n'ont ni React, ni DOM, ni stockage ; aucune dépendance ajoutée ;
// les deux langues portent les mêmes clés ; l'API publique est exportée par l'index.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { en } from "@/i18n/locales/en";
import { fr } from "@/i18n/locales/fr";

const ROOT = resolve(import.meta.dirname, "../../src/components/data-table");
const read = (path: string) => readFileSync(join(ROOT, path), "utf8");

function files(dir: string): string[] {
  return readdirSync(join(ROOT, dir)).flatMap((name) => {
    const relative = `${dir}/${name}`;
    return statSync(join(ROOT, relative)).isDirectory() ? files(relative) : [relative];
  });
}

/** Modules sans effet de bord ni accès au navigateur (testables sans DOM). */
const PURE = [
  "columns/state.ts",
  "columns/remap.ts",
  "columns/hidden.ts",
  "columns/types.ts",
  "views/model.ts",
  "views/validate.ts",
  "views/boot.ts",
  "views/types.ts",
  "export/csv.ts",
  "export/filename.ts",
  "export/types.ts",
];
const FORBIDDEN = [/from "react/, /from "@radix-ui/, /\bwindow\./, /\bdocument\./, /localStorage/, /sessionStorage/, /\bnavigator\b/, /i18next/];

describe("11. structure d'E7d", () => {
  it.each(PURE)("%s est pur : ni React, ni DOM, ni stockage", (path) => {
    const source = read(path).replace(/\/\/.*$/gm, "").replace(/\/\*[\s\S]*?\*\//g, "");
    for (const pattern of FORBIDDEN) expect(source, `${path} : ${String(pattern)}`).not.toMatch(pattern);
  });

  it("seul `local-store.ts` touche au stockage du navigateur dans views/", () => {
    const touching = files("views").filter((path) => /localStorage|sessionStorage/.test(read(path).replace(/\/\/.*$/gm, "")));
    expect(touching).toEqual(["views/local-store.ts"]);
  });

  it("seul `download.ts` touche au DOM dans export/", () => {
    const touching = files("export").filter((path) => /\bdocument\./.test(read(path).replace(/\/\/.*$/gm, "")));
    expect(touching).toEqual(["export/download.ts"]);
  });

  it("le noyau d'E7a n'importe rien d'E7d (le sens des dépendances ne s'inverse pas)", () => {
    for (const path of files("core")) expect(read(path), path).not.toMatch(/\.\.\/(columns|views|export)\//);
  });

  it("aucun module d'E7d n'importe d'écran, d'API générée ni de dépendance nouvelle", () => {
    const allowed = /^(react|react-i18next|@radix-ui\/react-dropdown-menu|@radix-ui\/react-dialog|clsx|tailwind-merge)$/;
    for (const path of [...files("columns"), ...files("views"), ...files("export"), "ManagedDataTable.tsx"]) {
      const source = read(path);
      expect(source, path).not.toMatch(/from "@\/(app|api)\//);
      for (const match of source.matchAll(/from "([^".@/][^"]*|@[^"/]+\/[^"]+)"/g)) {
        const specifier = match[1] ?? "";
        if (specifier.startsWith("@/")) continue;
        expect(specifier, `${path} importe ${specifier}`).toMatch(allowed);
      }
    }
  });

  it("package.json : aucune dépendance de tableur, de compression ou de CSV", () => {
    const manifest = JSON.parse(readFileSync(resolve(ROOT, "../../../package.json"), "utf8")) as { dependencies: Record<string, string> };
    expect(Object.keys(manifest.dependencies).filter((name) => /xlsx|exceljs|sheetjs|papaparse|jszip|fflate|csv/i.test(name))).toEqual([]);
  });

  it("l'index exporte l'API publique d'E7d", async () => {
    const index = await import("@/components/data-table");
    for (const name of ["ManagedDataTable", "createLocalViewStore", "sessionViewStore", "MAX_FROZEN_COLUMNS", "MIN_RESIZE_WIDTH", "MAX_RESIZE_WIDTH", "MAX_VIEWS_PER_TABLE"]) {
      expect(index, name).toHaveProperty(name);
    }
  });
});

function keys(value: unknown, prefix = ""): string[] {
  if (typeof value !== "object" || value === null) return [prefix];
  return Object.entries(value).flatMap(([key, child]) => keys(child, prefix === "" ? key : `${prefix}.${key}`));
}

describe("11. langues : parité des clés d'E7d", () => {
  const group = (locale: typeof fr, name: "columns" | "views" | "export") => keys(locale.dataTable[name]).sort();
  it.each(["columns", "views", "export"] as const)("dataTable.%s a les mêmes clés en français et en anglais, toutes non vides", (name) => {
    expect(group(en as unknown as typeof fr, name)).toEqual(group(fr, name));
    expect(group(fr, name).length).toBeGreaterThan(0);
  });

  it("les codes d'erreur d'export et de vues existent dans les deux langues", () => {
    for (const code of ["export_network", "export_forbidden", "export_too_many_rows", "export_failed", "view_empty_name", "view_name_too_long", "view_invalid_name", "view_duplicate_name", "view_too_many", "view_unknown"]) {
      expect(fr.dataTable.errors, code).toHaveProperty(code);
      expect(en.dataTable.errors, code).toHaveProperty(code);
    }
  });

  it("les textes de stockage couvrent tous les incidents", () => {
    for (const problem of ["unavailable", "unreadable", "unknown_version", "too_large", "quota"]) {
      expect(fr.dataTable.views.storage, problem).toHaveProperty(problem);
      expect(en.dataTable.views.storage, problem).toHaveProperty(problem);
    }
  });
});
