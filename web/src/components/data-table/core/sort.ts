import type { ColumnDef, Result, SortSpec, TableLanguage } from "../types";

import { cellValue } from "./cells";
import { compareDecimals, parseDecimal } from "./decimal";
import { fail, ok } from "./result";
import { compareText } from "./text";

type Comparator = (a: number, b: number) => number;

/** Compare deux lignes (par index) ; les clés sont calculées une seule fois par ligne. */
function comparator<Row>(
  rows: readonly Row[],
  column: ColumnDef<Row>,
  direction: SortSpec["direction"],
  language: TableLanguage,
): Comparator {
  const sign = direction === "asc" ? 1 : -1;
  // Les vides et les valeurs illisibles restent en dernier dans les deux sens.
  const build = <Key>(keys: (Key | null)[], compare: (a: Key, b: Key) => number): Comparator => {
    return (a, b) => {
      const left = keys[a] ?? null;
      const right = keys[b] ?? null;
      if (left === null || right === null) {
        return left === right ? 0 : left === null ? 1 : -1;
      }
      return sign * compare(left, right);
    };
  };
  const cells = rows.map((row) => cellValue(column, row));
  const values = cells.map((cell) =>
    cell.kind === "empty" || cell.kind === "invalid" ? null : cell.value,
  );
  if (column.type === "amount") {
    const amounts = values.map((value) => {
      const parsed = value === null ? null : parseDecimal(value);
      return parsed?.ok === true ? parsed.value : null;
    });
    return build(amounts, compareDecimals);
  }
  const { options } = column;
  if (column.type === "enum" && options !== undefined) {
    const ranks = values.map((value) =>
      value === null ? null : options.findIndex((option) => option.value === value),
    );
    return build(ranks, (a, b) => a - b);
  }
  return build(values, (a, b) => compareText(a, b, language));
}

/** Tri multiple et stable ; l'entrée n'est pas modifiée. */
export function sortRows<Row>(
  rows: readonly Row[],
  columns: readonly ColumnDef<Row>[],
  sort: readonly SortSpec[],
  language: TableLanguage,
): Result<Row[]> {
  const seen = new Set<string>();
  const comparators: Comparator[] = [];
  for (const { columnId, direction } of sort) {
    const column = columns.find((candidate) => candidate.id === columnId);
    if (column === undefined) return fail("unknown_column");
    if (column.sortable === false) return fail("not_sortable");
    if (seen.has(columnId)) return fail("duplicate_sort");
    seen.add(columnId);
    comparators.push(comparator(rows, column, direction, language));
  }
  const ordered = rows.map((row, index) => ({ row, index }));
  ordered.sort((a, b) => {
    for (const compare of comparators) {
      const result = compare(a.index, b.index);
      if (result !== 0) return result;
    }
    return a.index - b.index;
  });
  return ok(ordered.map((entry) => entry.row));
}
