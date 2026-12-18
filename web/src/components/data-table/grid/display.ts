// Texte affiché d'une cellule. Jamais d'arrondi ni de devise inventée (R4) : les montants viennent du noyau
// en décimal canonique et `formatMoney` ne tronque pas ce que le serveur a envoyé.
import {
  amountForLanguage,
  cellValue,
  dateForLanguage,
  type CellValue,
  type ColumnDef,
  type FilterSpec,
  type TableLanguage,
} from "../core";
import { formatDate, formatMoney } from "@/lib/format";

export interface CellDisplay {
  readonly value: CellValue;
  readonly text: string;
  /** Aligné à droite. */
  readonly numeric: boolean;
  /** Valeur reçue illisible : affichée telle quelle et signalée. */
  readonly invalid: boolean;
}

/** Montant formaté ; sans devise, le décimal seul (aucun symbole n'est deviné). */
export function displayMoney(amount: string, currency: string | null, language: TableLanguage): string {
  if (currency === null) return amountForLanguage(amount, language);
  try {
    return formatMoney(amount, currency, language);
  } catch {
    return `${amountForLanguage(amount, language)} ${currency}`;
  }
}

function displayDate(iso: string, language: TableLanguage): string {
  try {
    return formatDate(iso, language);
  } catch {
    return dateForLanguage(iso, language);
  }
}

export function displayCell<Row>(column: ColumnDef<Row>, row: Row, language: TableLanguage): CellDisplay {
  const value = cellValue(column, row);
  const numeric = column.type === "amount";
  switch (value.kind) {
    case "empty":
      return { value, text: "", numeric, invalid: false };
    case "invalid":
      return { value, text: value.raw, numeric, invalid: true };
    case "amount":
      return { value, text: displayMoney(value.value, value.currency, language), numeric, invalid: false };
    case "date":
      return { value, text: displayDate(value.value, language), numeric, invalid: false };
    case "enum": {
      const label = column.options?.find((option) => option.value === value.value)?.label;
      return { value, text: label ?? value.value, numeric, invalid: false };
    }
    case "text":
      return { value, text: value.value, numeric, invalid: false };
  }
}

/** Valeur canonique d'un filtre, lisible dans la langue (pour les pastilles de filtres actifs). */
export function filterValueText<Row>(column: ColumnDef<Row>, raw: string, language: TableLanguage): string {
  switch (column.type) {
    case "amount":
      return amountForLanguage(raw, language);
    case "date":
      return dateForLanguage(raw, language);
    case "enum":
      return column.options?.find((option) => option.value === raw)?.label ?? raw;
    case "text":
      return raw;
  }
}

export function filterSpecValues<Row>(column: ColumnDef<Row>, spec: FilterSpec, language: TableLanguage): string {
  const { value } = spec;
  if (value === null) return "";
  const texts = (typeof value === "string" ? [value] : value).map((item) => filterValueText(column, item, language));
  return texts.join(spec.op === "between" ? " – " : ", ");
}
