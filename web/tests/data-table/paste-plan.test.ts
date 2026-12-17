import { describe, expect, it } from "vitest";

import { planPaste, toTsv } from "@/components/data-table/core/tsv";
import type { PasteCell, TableLanguage } from "@/components/data-table/types";

import { columns, line, type Line } from "./fixtures";

const frozen = Object.freeze([
  Object.freeze(line("1")),
  Object.freeze(line("2", { currency: null })),
]);

function plan(
  text: string,
  anchor = { row: 0, column: 0 },
  rows: readonly Line[] = frozen,
  language: TableLanguage = "fr",
): readonly PasteCell[] {
  const result = planPaste(text, { rows, columns, language, anchor });
  if (!result.ok) throw new Error(result.code);
  return result.value.cells;
}
const outcomes = (cells: readonly PasteCell[]) =>
  cells.map((c) => (c.result.ok ? c.result.value : c.result.code));

describe("plan de collage", () => {
  it("donne une valeur ou un code par cellule, sans rien modifier", () => {
    const text = "Sable\t1 000 $US\t01/02/2026\tvalidee\tx\textra\r\n\t5\t31/02/2026\tdraft\r\n";
    expect(outcomes(plan(text))).toEqual([
      { kind: "text", value: "Sable" },
      { kind: "amount", value: "1000", currency: "USD" },
      { kind: "date", value: "2026-02-01" },
      { kind: "enum", value: "validated" },
      "read_only_cell",
      "out_of_bounds",
      { kind: "empty" },
      "missing_currency",
      "invalid_date",
      { kind: "enum", value: "draft" },
    ]);
  });

  it("refuse la devise étrangère et l'option inconnue", () => {
    expect(outcomes(plan("1 000 FC\t\tperdu", { row: 0, column: 1 }))).toEqual([
      "currency_mismatch",
      { kind: "empty" },
      "unknown_option",
    ]);
  });

  it("signale ce qui dépasse la dernière ligne ou une ancre négative", () => {
    expect(outcomes(plan("a\nb", { row: 1, column: 0 }))).toEqual([
      { kind: "text", value: "a" },
      "out_of_bounds",
    ]);
    expect(outcomes(plan("a", { row: -1, column: 0 }))).toEqual(["out_of_bounds"]);
  });

  it("propage le refus de l'analyse", () => {
    const options = { rows: frozen, columns, language: "fr", anchor: { row: 0, column: 0 } } as const;
    expect(planPaste('"', options)).toEqual({ ok: false, code: "unterminated_quote" });
  });

  it.each(["fr", "en"] as const)("relit ce que la copie écrit (%s)", (language) => {
    const rows = [
      line("1", { label: "=a\tb\n\"c\"", amount: "-1234567.50", status: "validated" }),
      line("2", { label: "'+x", amount: "0.10", currency: "CDF", day: null }),
    ];
    const text = toTsv(rows, columns.slice(0, 4), language);
    expect(outcomes(plan(text, { row: 0, column: 0 }, rows, language))).toEqual([
      { kind: "text", value: "=a\tb\n\"c\"" },
      { kind: "amount", value: "-1234567.50", currency: "USD" },
      { kind: "date", value: "2026-12-16" },
      { kind: "enum", value: "validated" },
      { kind: "text", value: "'+x" },
      { kind: "amount", value: "0.10", currency: "CDF" },
      { kind: "empty" },
      { kind: "enum", value: "draft" },
    ]);
  });
});
