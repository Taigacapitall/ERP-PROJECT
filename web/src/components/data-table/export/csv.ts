// CSV client des lignes chargées (E7d-2). Pur : aucune dépendance, aucun DOM.
// Séparateur `;`, UTF-8 avec BOM, fin de ligne CRLF, en-têtes = libellés traduits des colonnes affichées, dates ISO,
// montants au format de la langue (MÊME paramètre séparateur que la copie d'E7a), texte neutralisé contre
// l'injection de formule par la règle partagée du noyau (`neutralizeFormula`, prouvée par
// `docs/contrats/neutralisation_formules.json`). Montants et dates typés ne sont JAMAIS préfixés.
import {
  amountForLanguage,
  cellText,
  cellValue,
  neutralizeFormula,
  type ColumnDef,
  type DecimalSeparator,
  type TableLanguage,
} from "../core";

export const CSV_SEPARATOR = ";";
export const CSV_NEWLINE = "\r\n";
/** Marque d'ordre d'octets : sans elle, Excel sous Windows lit mal les accents d'un UTF-8. */
export const CSV_BOM = "\uFEFF";

const NEEDS_QUOTES = /[;"\r\n]/;
const quote = (field: string) => (NEEDS_QUOTES.test(field) ? `"${field.replaceAll('"', '""')}"` : field);

export interface CsvOptions {
  readonly language: TableLanguage;
  /** Séparateur décimal des montants ; absent, il suit la langue (comme la copie). */
  readonly decimalSeparator?: DecimalSeparator;
}

/** Valeur d'une cellule telle qu'écrite dans le fichier (avant mise entre guillemets). */
export function csvCell<Row>(column: ColumnDef<Row>, row: Row, options: CsvOptions): string {
  const cell = cellValue(column, row);
  switch (cell.kind) {
    case "empty":
      return "";
    case "amount":
      return amountForLanguage(cell.value, options.language, options.decimalSeparator);
    case "date":
      return cell.value;
    case "text":
    case "enum":
    case "invalid":
      return neutralizeFormula(cellText(column, row, options.language, options.decimalSeparator));
  }
}

/** Le fichier entier. Zéro ligne : BOM et en-têtes. */
export function buildCsv<Row>(rows: readonly Row[], columns: readonly ColumnDef<Row>[], options: CsvOptions): string {
  const line = (fields: readonly string[]) => fields.map(quote).join(CSV_SEPARATOR) + CSV_NEWLINE;
  const parts: string[] = [CSV_BOM, line(columns.map((column) => neutralizeFormula(column.header)))];
  for (const row of rows) parts.push(line(columns.map((column) => csvCell(column, row, options))));
  return parts.join("");
}
