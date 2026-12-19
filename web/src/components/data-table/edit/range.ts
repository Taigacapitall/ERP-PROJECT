// Plage de cellules : fonctions pures. La cellule active reste l'ANCRE (comme un tableur) ; seule `focus` bouge.
import type { GridPosition } from "../grid/types";

export interface CellRange {
  readonly anchor: GridPosition;
  readonly focus: GridPosition;
}

export interface Bounds {
  readonly top: number;
  readonly bottom: number;
  readonly left: number;
  readonly right: number;
}

export function boundsOf({ anchor, focus }: CellRange): Bounds {
  return {
    top: Math.min(anchor.row, focus.row),
    bottom: Math.max(anchor.row, focus.row),
    left: Math.min(anchor.column, focus.column),
    right: Math.max(anchor.column, focus.column),
  };
}

export const cellCount = ({ top, bottom, left, right }: Bounds): number => (bottom - top + 1) * (right - left + 1);

/** Plage d'une seule cellule : traitée comme « pas de plage ». */
export const isSingle = (range: CellRange): boolean =>
  range.anchor.row === range.focus.row && range.anchor.column === range.focus.column;

/** Tout le tableau, ou `null` s'il est vide. */
export function fullRange(rowCount: number, columnCount: number): CellRange | null {
  if (rowCount <= 0 || columnCount <= 0) return null;
  return { anchor: { row: 0, column: 0 }, focus: { row: rowCount - 1, column: columnCount - 1 } };
}

/** Recadre une plage après un changement de lignes ou de colonnes ; `null` si elle n'a plus de sens. */
export function clampRange(range: CellRange, rowCount: number, columnCount: number): CellRange | null {
  if (rowCount <= 0 || columnCount <= 0) return null;
  const clamp = (value: number, max: number) => Math.min(Math.max(value, 0), max - 1);
  const at = ({ row, column }: GridPosition): GridPosition => ({ row: clamp(row, rowCount), column: clamp(column, columnCount) });
  return { anchor: at(range.anchor), focus: at(range.focus) };
}

/** Colonnes [de, à] de la plage sur cette ligne, ou `null` si la ligne n'en fait pas partie. */
export function spanOfRow(range: CellRange | null, row: number): readonly [number, number] | null {
  if (range === null || isSingle(range)) return null;
  const { top, bottom, left, right } = boundsOf(range);
  return row >= top && row <= bottom ? [left, right] : null;
}

/** Cellule de données (ni en-tête ni case de sélection). */
export const isDataCell = ({ row, column }: GridPosition): boolean => row >= 0 && column >= 0;
