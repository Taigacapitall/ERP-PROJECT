import { describe, expect, it } from "vitest";

import { filterRows } from "@/components/data-table/core/filter";
import type { FilterOp, FilterSpec } from "@/components/data-table/types";

import { columns, line } from "./fixtures";

const rows = [
  line("a", { label: "Électricité", amount: "0.1", day: "2026-01-10", status: "draft" }),
  line("b", { label: "Eau 007", amount: "0.10", day: "2026-02-10", status: "validated" }),
  line("c", { label: "Loyer", amount: "-3", day: "2026-03-10", status: "validated" }),
  line("d", { label: null, amount: null, day: null, status: null }),
];

function ids(columnId: string, op: FilterOp, value: FilterSpec["value"] = null): string {
  const result = filterRows(rows, columns, [{ columnId, op, value }], "fr");
  if (!result.ok) throw new Error(result.code);
  return result.value.map((row) => row.id).join("");
}

describe("filtres", () => {
  it.each([
    ["eq", "electricite", "a"],
    ["ne", "loyer", "abd"],
    ["in", ["LOYER", "eau 007"], "bc"],
    ["contains", "TRIC", "a"],
    ["startswith", "éle", "a"],
    ["empty", null, "d"],
    ["notempty", null, "abc"],
  ] as const)("texte : %s %j", (op, value, expected) => {
    expect(ids("label", op, value)).toBe(expected);
  });

  it("texte : l'égalité ne confond pas 007 et 7", () => {
    expect(ids("label", "eq", "eau 7")).toBe("");
  });

  it.each([
    ["eq", "0.100", "ab"],
    ["ne", "0.1", "cd"],
    ["in", ["-3", "5"], "c"],
    ["gt", "0", "ab"],
    ["gte", "0.1", "ab"],
    ["lt", "0.1", "c"],
    ["lte", "0.1", "abc"],
    ["between", ["-3", "0"], "c"],
    ["empty", null, "d"],
  ] as const)("montant : %s %j", (op, value, expected) => {
    expect(ids("amount", op, value)).toBe(expected);
  });

  it.each([
    ["eq", "2026-02-10", "b"],
    ["gt", "2026-02-10", "c"],
    ["gte", "2026-02-10", "bc"],
    ["lt", "2026-02-10", "a"],
    ["lte", "2026-02-10", "ab"],
    ["between", ["2026-01-10", "2026-02-10"], "ab"],
  ] as const)("date : %s %j", (op, value, expected) => {
    expect(ids("day", op, value)).toBe(expected);
  });

  it("liste : égalité sur la valeur, pas sur le libellé", () => {
    expect(ids("status", "eq", "validated")).toBe("bc");
    expect(ids("status", "in", ["draft"])).toBe("a");
    expect(ids("status", "ne", "draft")).toBe("bcd");
  });

  it("survit à un aller-retour JSON et combine les filtres", () => {
    const filters: FilterSpec[] = [
      { columnId: "status", op: "eq", value: "validated" },
      { columnId: "amount", op: "gt", value: "0" },
    ];
    const copy = JSON.parse(JSON.stringify(filters)) as FilterSpec[];
    expect(filterRows(rows, columns, copy, "fr")).toEqual(filterRows(rows, columns, filters, "fr"));
    expect(filterRows(rows, columns, copy, "fr")).toEqual({ ok: true, value: [rows[1]] });
  });

  it.each([
    [{ columnId: "x", op: "eq", value: "1" }, "unknown_column"],
    [{ columnId: "amount", op: "contains", value: "1" }, "operator_not_allowed"],
    [{ columnId: "label", op: "gt", value: "1" }, "operator_not_allowed"],
    [{ columnId: "amount", op: "eq", value: "1,5" }, "invalid_filter_value"],
    [{ columnId: "day", op: "eq", value: "2026-02-30" }, "invalid_filter_value"],
    [{ columnId: "amount", op: "between", value: ["1"] }, "invalid_filter_value"],
    [{ columnId: "label", op: "in", value: [] }, "invalid_filter_value"],
    [{ columnId: "label", op: "eq", value: "" }, "invalid_filter_value"],
    [{ columnId: "label", op: "empty", value: "x" }, "invalid_filter_value"],
  ] as const)("refuse %j", (filter, code) => {
    expect(filterRows(rows, columns, [filter], "fr")).toEqual({ ok: false, code });
  });
});
