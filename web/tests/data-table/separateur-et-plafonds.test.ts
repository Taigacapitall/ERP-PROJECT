import { describe, expect, it } from "vitest";

import * as core from "@/components/data-table/core";
import { amountForLanguage, defaultDecimalSeparator } from "@/components/data-table/core/amount-input";
import { toTsv } from "@/components/data-table/core/tsv";

import { columns, line } from "./fixtures";

describe("séparateur décimal : paramètre du sérialiseur (E7a-2)", () => {
  it("garde le comportement actuel quand il est absent", () => {
    expect(amountForLanguage("1240.00", "fr")).toBe("1240,00");
    expect(amountForLanguage("1240.00", "en")).toBe("1240.00");
    expect(defaultDecimalSeparator("fr")).toBe(",");
    expect(defaultDecimalSeparator("en")).toBe(".");
  });

  it("n'est plus lu en dur dans la langue", () => {
    expect(amountForLanguage("1240.00", "fr", ".")).toBe("1240.00");
    expect(amountForLanguage("-5.00", "en", ",")).toBe("-5,00");
    expect(amountForLanguage("12", "fr", ",")).toBe("12");
  });

  it("traverse la copie sans changer le reste", () => {
    const rows = [line("1", { amount: "-1234567.50" })];
    const amount = columns.slice(1, 2);
    expect(toTsv(rows, amount, "fr")).toBe("-1234567,50\r\n");
    expect(toTsv(rows, amount, "fr", { decimalSeparator: "." })).toBe("-1234567.50\r\n");
    expect(toTsv(rows, amount, "en", { decimalSeparator: "," })).toBe("-1234567,50\r\n");
  });
});

describe("plafonds de collage : constantes nommées exportées (E7a-6)", () => {
  it("sont exportées par core/index.ts et alimentent PASTE_LIMITS", () => {
    expect(core.MAX_PASTE_CELLS).toBe(100_000);
    expect(core.MAX_PASTE_BYTES).toBe(5 * 1024 * 1024);
    expect(core.PASTE_LIMITS).toEqual({ maxCells: core.MAX_PASTE_CELLS, maxBytes: core.MAX_PASTE_BYTES });
  });
});
