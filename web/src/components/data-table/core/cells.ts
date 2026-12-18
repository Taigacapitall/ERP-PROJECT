import type { CellValue, ColumnDef, DecimalSeparator, TableLanguage } from "../types";

import { amountForLanguage } from "./amount-input";
import { dateForLanguage, isoDay } from "./date-input";
import { canonicalDecimal } from "./decimal";

export function cellCurrency<Row>(column: ColumnDef<Row>, row: Row): string | null {
  const currency = column.currency?.(row) ?? "";
  return currency === "" ? null : currency;
}

export function cellValue<Row>(column: ColumnDef<Row>, row: Row): CellValue {
  const raw = column.accessor(row) ?? "";
  if (raw === "") return { kind: "empty" };
  switch (column.type) {
    case "text":
      return { kind: "text", value: raw };
    case "amount": {
      const amount = canonicalDecimal(raw);
      return amount.ok
        ? { kind: "amount", value: amount.value, currency: cellCurrency(column, row) }
        : { kind: "invalid", raw, code: amount.code };
    }
    case "date": {
      const day = isoDay(raw);
      return day.ok ? { kind: "date", value: day.value } : { kind: "invalid", raw, code: day.code };
    }
    case "enum":
      return column.options === undefined || column.options.some((option) => option.value === raw)
        ? { kind: "enum", value: raw }
        : { kind: "invalid", raw, code: "unknown_option" };
  }
}

/** Texte d'une cellule tel qu'on le copie ou le saisit. Une valeur illisible est rendue telle quelle. */
export function cellText<Row>(
  column: ColumnDef<Row>,
  row: Row,
  language: TableLanguage,
  decimalSeparator?: DecimalSeparator,
): string {
  const cell = cellValue(column, row);
  switch (cell.kind) {
    case "empty":
      return "";
    case "invalid":
      return cell.raw;
    case "amount":
      return amountForLanguage(cell.value, language, decimalSeparator);
    case "date":
      return dateForLanguage(cell.value, language);
    case "enum":
      return column.options?.find((option) => option.value === cell.value)?.label ?? cell.value;
    case "text":
      return cell.value;
  }
}
