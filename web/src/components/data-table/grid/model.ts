// Ce que la grille affiche : le noyau d'E7a décide (tri, filtre, totaux, requête), la grille n'ajoute aucune règle.
import {
  cellCurrency,
  filterRows,
  sortRows,
  toListQuery,
  totalsByCurrency,
  type ColumnDef,
  type ErrorCode,
  type QueryParams,
  type Result,
  type ServerField,
  type TableLanguage,
  type Total,
} from "../core";

import type { GridMode, QueryState } from "./types";

export interface GridView<Row> {
  readonly rows: readonly Row[];
  readonly error: ErrorCode | null;
  readonly totals: readonly Total[];
}

/**
 * Local : filtre puis tri. Serveur : les lignes reçues, dans l'ordre reçu, sans aucun tri ni filtre
 * (ce serait mentir sur des données partielles). Une erreur du noyau donne zéro ligne, jamais des lignes non filtrées.
 */
export function buildView<Row>(
  rows: readonly Row[],
  columns: readonly ColumnDef<Row>[],
  state: QueryState,
  mode: GridMode,
  language: TableLanguage,
): GridView<Row> {
  if (mode === "server") return { rows, error: null, totals: totalsByCurrency(rows, columns) };
  const filtered = filterRows(rows, columns, state.filters, language);
  if (!filtered.ok) return { rows: [], error: filtered.code, totals: [] };
  const sorted = sortRows(filtered.value, columns, state.sort, language);
  if (!sorted.ok) return { rows: [], error: sorted.code, totals: [] };
  return { rows: sorted.value, error: null, totals: totalsByCurrency(sorted.value, columns) };
}

export function buildQuery(
  mode: GridMode,
  state: QueryState,
  fields: readonly ServerField[],
): Result<QueryParams | null> {
  if (mode === "local") return { ok: true, value: null };
  return toListQuery(state.sort, state.filters, fields);
}

/** Vrai si la colonne mêle plusieurs devises : le tri compare alors des montants sans les convertir. */
export function hasMixedCurrencies<Row>(rows: readonly Row[], column: ColumnDef<Row>): boolean {
  let first: string | null | undefined;
  for (const row of rows) {
    const currency = cellCurrency(column, row);
    if (first === undefined) first = currency;
    else if (currency !== first) return true;
  }
  return false;
}
