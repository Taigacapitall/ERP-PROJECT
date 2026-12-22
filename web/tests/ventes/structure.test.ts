import { describe, expect, it } from "vitest";

import { sourceFiles } from "../files";

describe("structure de features/ventes", () => {
  const files = sourceFiles().filter((file) => file.path.startsWith("src/features/ventes/"));

  it("n'appelle jamais fetch et n'importe pas le noyau du tableau (sauf useListQuery)", () => {
    expect(files.length).toBeGreaterThan(10);
    for (const file of files) {
      expect(/(?<![\w.])fetch\s*\(/.test(file.content), file.path).toBe(false);
      if (!file.path.endsWith("useListQuery.ts")) {
        expect(file.content.includes("components/data-table/core"), file.path).toBe(false);
      }
    }
  });
});
