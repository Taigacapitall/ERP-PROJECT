// Saisie d'une cellule : texte tapé -> valeur typée, avec les règles d'E7a. Refuser plutôt que deviner.
import {
  amountForLanguage,
  cellCurrency,
  cellText,
  cellValue,
  compareDecimals,
  parseAmount,
  parseDate,
  parseDecimal,
  type CellValue,
  type ErrorCode,
  type TableLanguage,
} from "../core";
import type { GridColumn } from "../grid/types";

import type { EditCode } from "./types";

export type EditResult<T> = { readonly ok: true; readonly value: T } | { readonly ok: false; readonly code: EditCode };

const ok = <T>(value: T): EditResult<T> => ({ ok: true, value });
const fail = (code: EditCode): EditResult<never> => ({ ok: false, code });
const lift = <T>(result: { readonly ok: true; readonly value: T } | { readonly ok: false; readonly code: ErrorCode }): EditResult<T> =>
  result;

/** Vrai si la colonne accepte l'édition par cellule : `editable` (noyau) ; l'écran peut aussi la couper. */
export const isEditable = <Row>(column: GridColumn<Row>): boolean => column.editable === true;

/**
 * Valeur typée d'un texte saisi. Un texte vide est un EFFACEMENT : refusé (`not_clearable`) tant que la colonne
 * n'est pas `clearable` (E7c-6). Le texte d'une colonne `text` est pris tel quel : une apostrophe tapée est
 * une apostrophe (seul le collage défait la neutralisation des formules).
 */
export function parseEdit<Row>(
  column: GridColumn<Row>,
  row: Row,
  input: string,
  language: TableLanguage,
): EditResult<CellValue> {
  if (!isEditable(column)) return fail("read_only_cell");
  const empty = column.type === "text" ? input === "" : input.trim() === "";
  if (empty) return column.clearable === true ? ok({ kind: "empty" }) : fail("not_clearable");
  switch (column.type) {
    case "text":
      return ok({ kind: "text", value: input });
    case "enum":
      return column.options?.some((option) => option.value === input) === true
        ? ok({ kind: "enum", value: input })
        : fail("unknown_option");
    case "date": {
      const day = lift(parseDate(input, language));
      return day.ok ? ok({ kind: "date", value: day.value }) : day;
    }
    case "amount": {
      const currency = cellCurrency(column, row);
      if (column.currency !== undefined && currency === null) return fail("missing_currency");
      const amount = lift(parseAmount(input, { language, currency }));
      return amount.ok ? ok({ kind: "amount", value: amount.value, currency }) : amount;
    }
  }
}

/** Texte proposé à l'ouverture de l'éditeur : relisible par `parseEdit` (montant selon la LANGUE, date locale). */
export function editorText<Row>(column: GridColumn<Row>, row: Row, language: TableLanguage): string {
  const value = cellValue(column, row);
  if (value.kind === "enum") return value.value;
  if (value.kind === "amount") return amountForLanguage(value.value, language);
  return cellText(column, row, language);
}

/** Deux valeurs désignent la même chose ? (`100` et `100.00` : oui ; `007` et `7` : non, ce sont des textes.) */
export function sameValue(a: CellValue, b: CellValue): boolean {
  if (a.kind === "empty") return b.kind === "empty";
  if (a.kind === "amount" && b.kind === "amount") {
    const [left, right] = [parseDecimal(a.value), parseDecimal(b.value)];
    return left.ok && right.ok ? compareDecimals(left.value, right.value) === 0 : a.value === b.value;
  }
  if (a.kind === "invalid" || b.kind === "invalid") return false;
  return a.kind === b.kind && a.value === b.value;
}

/** Valeur canonique envoyée à l'écran : texte, décimal, date ISO, valeur d'option ; `null` pour effacer. */
export function wireValue(value: CellValue): string | null {
  return value.kind === "empty" || value.kind === "invalid" ? null : value.value;
}
