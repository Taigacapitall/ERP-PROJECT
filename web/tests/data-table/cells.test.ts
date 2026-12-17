import { describe, expect, it } from "vitest";

import { cellCurrency, cellText, cellValue } from "@/components/data-table/core/cells";

import { columns, line } from "./fixtures";

const [label, amount, day, status] = columns as [
  (typeof columns)[number],
  (typeof columns)[number],
  (typeof columns)[number],
  (typeof columns)[number],
];

describe("cellules", () => {
  it("donne une valeur typée", () => {
    const row = line("1", { amount: "007.50" });
    expect(cellValue(label, row)).toEqual({ kind: "text", value: "Ciment" });
    expect(cellValue(amount, row)).toEqual({ kind: "amount", value: "7.50", currency: "USD" });
    expect(cellValue(day, row)).toEqual({ kind: "date", value: "2026-12-16" });
    expect(cellValue(status, row)).toEqual({ kind: "enum", value: "draft" });
  });

  it("distingue le vide et l'invalide", () => {
    const row = line("1", { label: "", amount: "1,5", day: null, status: "perdu", currency: "" });
    expect(cellValue(label, row)).toEqual({ kind: "empty" });
    expect(cellValue(day, row)).toEqual({ kind: "empty" });
    expect(cellValue(amount, row)).toMatchObject({ kind: "invalid", code: "invalid_decimal" });
    expect(cellValue(status, row)).toMatchObject({ kind: "invalid", code: "unknown_option" });
    expect(cellCurrency(amount, row)).toBeNull();
  });

  it("écrit le texte selon la langue", () => {
    const row = line("1", { status: "validated" });
    expect(cellText(amount, row, "fr")).toBe("10,00");
    expect(cellText(day, row, "en")).toBe("12/16/2026");
    expect(cellText(status, row, "fr")).toBe("Validée");
  });
});
