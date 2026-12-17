import { describe, expect, it } from "vitest";

import { sortRows } from "@/components/data-table/core/sort";
import type { SortSpec } from "@/components/data-table/types";

import { columns, line, type Line } from "./fixtures";

function order(rows: readonly Line[], ...sort: SortSpec[]): string[] {
  const result = sortRows(rows, columns, sort, "fr");
  if (!result.ok) throw new Error(result.code);
  return result.value.map((row) => row.id);
}
const asc = (columnId: string): SortSpec => ({ columnId, direction: "asc" });
const desc = (columnId: string): SortSpec => ({ columnId, direction: "desc" });

describe("tri", () => {
  it("trie naturellement, sans tenir compte des accents ni de la casse", () => {
    const rows = [
      line("a", { label: "FA-2026-0412" }),
      line("b", { label: "FA-2026-99" }),
      line("c", { label: "été" }),
      line("d", { label: "Ete" }),
      line("e", { label: "fa-2026-0411" }),
    ];
    expect(order(rows, asc("label"))).toEqual(["c", "d", "b", "e", "a"]);
  });

  it("compare les montants exactement et reste stable", () => {
    const rows = [
      line("a", { amount: "0.1" }),
      line("b", { amount: "0.09" }),
      line("c", { amount: "0.10" }),
      line("d", { amount: "9007199254740993" }),
      line("e", { amount: "9007199254740992" }),
    ];
    expect(order(rows, asc("amount"))).toEqual(["b", "a", "c", "e", "d"]);
    expect(order(rows, desc("amount"))).toEqual(["d", "e", "a", "c", "b"]);
  });

  it("met les vides et les invalides en dernier dans les deux sens", () => {
    const rows = [
      line("a", { day: null }),
      line("b", { day: "2026-01-02" }),
      line("c", { day: "n/a" }),
      line("d", { day: "2025-12-31" }),
    ];
    expect(order(rows, asc("day"))).toEqual(["d", "b", "a", "c"]);
    expect(order(rows, desc("day"))).toEqual(["b", "d", "a", "c"]);
  });

  it("applique plusieurs critères et l'ordre des options, sans muter l'entrée", () => {
    const rows = Object.freeze([
      line("a", { status: "validated", amount: "1" }),
      line("b", { status: "draft", amount: "1" }),
      line("c", { status: "draft", amount: "2" }),
    ]);
    expect(order(rows, asc("status"), desc("amount"))).toEqual(["c", "b", "a"]);
    expect(rows.map((r) => r.id)).toEqual(["a", "b", "c"]);
  });

  it.each([
    [[asc("inconnue")], "unknown_column"],
    [[asc("id")], "not_sortable"],
    [[asc("day"), desc("day")], "duplicate_sort"],
  ] as const)("refuse %j", (sort, code) => {
    expect(sortRows([], columns, sort, "fr")).toEqual({ ok: false, code });
  });
});
