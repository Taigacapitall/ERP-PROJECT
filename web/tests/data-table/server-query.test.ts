import { describe, expect, it } from "vitest";

import {
  MAX_FILTERS,
  MAX_IN_VALUES,
  MAX_PARAM_LENGTH,
  MAX_SORT_TERMS,
  toListQuery,
} from "@/components/data-table/core/server-query";
import type { FilterOp, FilterSpec, ServerField, SortSpec } from "@/components/data-table/types";

const range: readonly FilterOp[] = ["eq", "gt", "gte", "lt", "lte"];
const text: readonly FilterOp[] = ["eq", "ne", "in", "contains", "startswith"];
const fields: readonly ServerField[] = [
  { name: "id", kind: "id", ops: ["eq", "ne", "in"], sortable: true },
  { name: "number", kind: "string", ops: text, sortable: false },
  { name: "currency", kind: "enum", ops: ["eq", "ne", "in"], sortable: false, choices: ["USD", "CDF"] },
  { name: "is_active", kind: "bool", ops: ["eq"], sortable: false },
  { name: "invoice_date", kind: "date", ops: range, sortable: true },
  { name: "due_date", kind: "date", ops: range, sortable: true },
  { name: "updated_at", kind: "datetime", ops: range, sortable: true },
];
const by = (columnId: string, direction: "asc" | "desc" = "asc"): SortSpec => ({ columnId, direction });
const where = (columnId: string, op: FilterOp, value: FilterSpec["value"]): FilterSpec => ({
  columnId,
  op,
  value,
});
const refusal = (filters: FilterSpec[], sort: SortSpec[] = []) => {
  const result = toListQuery(sort, filters, fields);
  return result.ok ? "accepted" : result.code;
};

describe("requête serveur (vorpal/plateforme/api/filters.py)", () => {
  it("reprend les plafonds de filters.py", () => {
    expect([MAX_SORT_TERMS, MAX_FILTERS, MAX_IN_VALUES, MAX_PARAM_LENGTH]).toEqual([3, 10, 50, 500]);
  });

  it("produit des paramètres D3 ordonnés", () => {
    expect(
      toListQuery(
        [by("invoice_date", "desc"), by("id")],
        [
          where("currency", "eq", "USD"),
          where("number", "in", ["FA-1", "FA-2"]),
          where("updated_at", "gte", "2026-12-16T10:00:00Z"),
        ],
        fields,
      ),
    ).toEqual({
      ok: true,
      value: [
        ["sort", "-invoice_date,id"],
        ["filter[currency]", "USD"],
        ["filter[number][in]", "FA-1,FA-2"],
        ["filter[updated_at][gte]", "2026-12-16T10:00:00Z"],
      ],
    });
    expect(toListQuery([], [], fields)).toEqual({ ok: true, value: [] });
  });

  it("refuse les tris interdits", () => {
    const four = ["id", "invoice_date", "due_date", "updated_at"].map((id) => by(id));
    expect(refusal([], four)).toBe("too_many_sorts");
    expect(refusal([], [by("id"), by("id", "desc")])).toBe("duplicate_sort");
    expect(refusal([], [by("number")])).toBe("not_sortable");
    expect(refusal([], [by("total")])).toBe("field_not_allowed");
  });

  it.each([
    [where("total", "eq", "1"), "field_not_allowed"],
    [where("invoice_date", "ne", "2026-01-01"), "operator_not_allowed"],
    [where("invoice_date", "between", ["2026-01-01", "2026-02-01"]), "local_operator"],
    [where("number", "empty", null), "local_operator"],
    [where("number", "notempty", null), "local_operator"],
    [where("number", "eq", ""), "invalid_filter_value"],
    [where("number", "eq", "x".repeat(201)), "value_too_long"],
    [where("number", "in", ["a,b"]), "comma_in_list_value"],
    [where("number", "in", []), "invalid_filter_value"],
    [where("number", "in", Array<string>(51).fill("a")), "too_many_list_values"],
    [where("number", "in", Array<string>(3).fill("x".repeat(180))), "value_too_long"],
    [where("currency", "eq", "EUR"), "invalid_filter_value"],
    [where("is_active", "eq", "oui"), "invalid_filter_value"],
    [where("invoice_date", "eq", "2026-02-30"), "invalid_filter_value"],
    [where("updated_at", "eq", "2026-12-16T10:00:00"), "invalid_filter_value"],
  ] as const)("refuse %j", (filter, code) => {
    expect(refusal([filter])).toBe(code);
  });

  it("refuse les doublons et plus de 10 filtres", () => {
    const one = where("number", "eq", "a");
    expect(refusal([one, one])).toBe("duplicate_filter");
    expect(refusal(Array<FilterSpec>(11).fill(one))).toBe("too_many_filters");
  });

  it("compte les caractères comme Python, pas les unités UTF-16", () => {
    expect(refusal([where("number", "eq", "🙂".repeat(200))])).toBe("accepted");
    expect(refusal([where("number", "eq", "🙂".repeat(201))])).toBe("value_too_long");
  });
});
