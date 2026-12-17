// Totaux par devise : jamais de somme entre devises, jamais de flottant.
import type { ColumnDef, Decimal, Total } from "../types";

import { cellCurrency, cellValue } from "./cells";
import { addDecimals, formatDecimal, parseDecimal } from "./decimal";

interface Group {
  sum: Decimal;
  rowCount: number;
  invalidCount: number;
}

const byCurrency = (a: string | null, b: string | null) => {
  if (a === null || b === null) return a === b ? 0 : a === null ? 1 : -1;
  return a.localeCompare(b);
};

export function totalsByCurrency<Row>(
  rows: readonly Row[],
  columns: readonly ColumnDef<Row>[],
): Total[] {
  return columns
    .filter((column) => column.type === "amount" && column.totalizable === true)
    .flatMap((column) => {
      const groups = new Map<string | null, Group>();
      for (const row of rows) {
        const cell = cellValue(column, row);
        if (cell.kind !== "amount" && cell.kind !== "invalid") continue;
        const currency = cellCurrency(column, row);
        let group = groups.get(currency);
        if (group === undefined) {
          group = { sum: { units: 0n, scale: 0 }, rowCount: 0, invalidCount: 0 };
          groups.set(currency, group);
        }
        const amount = cell.kind === "amount" ? parseDecimal(cell.value) : null;
        if (amount?.ok === true) {
          group.sum = addDecimals(group.sum, amount.value);
          group.rowCount += 1;
        } else {
          group.invalidCount += 1;
        }
      }
      return [...groups]
        .sort(([a], [b]) => byCurrency(a, b))
        .map(([currency, { sum, rowCount, invalidCount }]) => ({
          columnId: column.id,
          currency,
          total: formatDecimal(sum),
          rowCount,
          invalidCount,
        }));
    });
}
