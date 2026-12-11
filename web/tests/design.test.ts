import { execFileSync } from "node:child_process";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { buttonVariants } from "@/components/ui/button-variants";
import { cn } from "@/lib/utils";

import { sourceFiles, WEB } from "./files";

describe("jetons de design", () => {
  it("le thème Tailwind est à jour avec tokens.json", () => {
    const script = join(WEB, "scripts", "generate-theme.mjs");
    expect(() => execFileSync(process.execPath, [script, "--check"])).not.toThrow();
  });

  it("aucune couleur ni valeur improvisée hors des jetons", () => {
    const forbidden =
      /#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|oklch)\(|(?<![\w-])(?:bg|text|border|rounded|shadow|font|p|m|w|h|gap)-\[|style=\{/;
    const offenders = sourceFiles()
      .filter((file) => !file.path.startsWith("src/design/") && file.path !== "src/api/schema.d.ts")
      .filter((file) => forbidden.test(file.content))
      .map((file) => file.path);
    expect(offenders).toEqual([]);
  });

  it("la fusion de classes garde la taille ET la couleur du texte", () => {
    expect(cn("text-t-corps", "text-texte")).toBe("text-t-corps text-texte");
    expect(cn("text-t-corps", "text-t-h1")).toBe("text-t-h1");
    expect(buttonVariants({ variant: "contour" })).toContain("text-titre");
    expect(cn(buttonVariants({ variant: "contour" }))).toContain("text-t-tableau");
  });
});
