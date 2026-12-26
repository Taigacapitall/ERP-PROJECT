import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { WEB } from "../files";

const ROOT = join(WEB, "packages", "offline-core");
/** R8 : ni DOM, ni service worker, ni stockage du navigateur, ni bibliothèque d'interface. */
const FORBIDDEN =
  /\b(document|window)\s*\.|\bnavigator\b|\bServiceWorker\w*|\bself\s*\.|\bimportScripts\b|\blocalStorage\b|\bsessionStorage\b|\bindexedDB\b|\bIDB[A-Z]\w*|\bHTMLElement\b|\bfetch\s*\(|lib\s*:\s*\[[^\]]*['"]dom/i;

const files = readdirSync(ROOT, { recursive: true, withFileTypes: true })
  .filter((item) => item.isFile() && /\.(ts|json)$/.test(item.name))
  .map((item) => join(item.parentPath, item.name));

describe("R8 : offline-core est du TypeScript pur", () => {
  it("n'utilise ni DOM ni service worker", () => {
    expect(files.length).toBeGreaterThan(5);
    expect(files.filter((file) => FORBIDDEN.test(readFileSync(file, "utf8")))).toEqual([]);
  });

  it("n'importe que ses propres fichiers", () => {
    const imports = files.flatMap((file) =>
      [...readFileSync(file, "utf8").matchAll(/from\s+["']([^"']+)["']/g)].map((match) => match[1] ?? ""),
    );
    expect(imports.filter((name) => !name.startsWith("./"))).toEqual([]);
  });

  it("est compilé sans la bibliothèque DOM", () => {
    const config = JSON.parse(readFileSync(join(ROOT, "tsconfig.json"), "utf8")) as { compilerOptions: { lib: string[]; types: string[] } };
    expect(config.compilerOptions.lib).toEqual(["ES2023"]);
    expect(config.compilerOptions.types).toEqual([]);
  });
});
