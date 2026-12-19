// Presse-papiers (E7c-5) : événements DOM `copy` / `paste`, jamais `navigator.clipboard`.
// Lecture : `text/plain` SEULEMENT. Tout `text/html` est ignoré : aucun HTML collé n'est interprété.
import { toTsv, type DecimalSeparator, type TableLanguage } from "../core";
import type { GridColumn } from "../grid/types";

import type { Bounds } from "./range";

/** Texte brut d'un `clipboardData`, ou `null` s'il n'y en a pas. */
export function plainText(data: Pick<DataTransfer, "getData"> | null): string | null {
  if (data === null) return null;
  const text = data.getData("text/plain");
  return text === "" ? null : text;
}

/** TSV de la plage, sans en-têtes (comme Excel), colonnes AFFICHÉES, formules neutralisées (noyau d'E7a). */
export function copyText<Row>(
  rows: readonly Row[],
  columns: readonly GridColumn<Row>[],
  bounds: Bounds,
  language: TableLanguage,
  decimalSeparator?: DecimalSeparator,
): string {
  const options = decimalSeparator === undefined ? {} : { decimalSeparator };
  return toTsv(rows.slice(bounds.top, bounds.bottom + 1), columns.slice(bounds.left, bounds.right + 1), language, options);
}
