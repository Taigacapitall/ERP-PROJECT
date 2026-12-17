import { readdirSync, readFileSync } from "node:fs";
import { dirname, join, relative, resolve, sep } from "node:path";

import ts from "typescript";
import { describe, expect, it } from "vitest";

import * as core from "@/components/data-table/core";

const ROOT = resolve(import.meta.dirname, "../../src/components/data-table");
const files = [
  join(ROOT, "types.ts"),
  ...readdirSync(join(ROOT, "core")).map((name) => join(ROOT, "core", name)),
];
const code = (file: string) =>
  ts.transpileModule(readFileSync(file, "utf8"), {
    compilerOptions: { removeComments: true, target: ts.ScriptTarget.ES2023 },
  }).outputText;

describe("pureté du noyau", () => {
  it("s'importe sans DOM", () => {
    expect(typeof window).toBe("undefined");
    expect(typeof document).toBe("undefined");
    expect(Object.keys(core)).toContain("toListQuery");
  });

  it("n'importe que ses propres fichiers", () => {
    const outside = files.flatMap((file) =>
      ts
        .preProcessFile(readFileSync(file, "utf8"), true, true)
        .importedFiles.map((imported) => imported.fileName)
        .filter((name) => {
          if (!name.startsWith(".")) return true;
          const target = relative(ROOT, resolve(dirname(file), name)).split(sep);
          return target[0] !== "core" && target[0] !== "types";
        }),
    );
    expect(outside).toEqual([]);
  });

  it("n'emploie aucune API de navigateur", () => {
    for (const file of files) {
      expect(code(file), file).not.toMatch(/\b(?:window|document|navigator|localStorage)\b/);
    }
  });

  it.each(["decimal.ts", "amount-input.ts", "totals.ts"])("%s n'emploie aucun flottant", (name) => {
    expect(code(join(ROOT, "core", name))).not.toMatch(/\bNumber\(|\bparseFloat\b|\bMath\./);
  });
});
