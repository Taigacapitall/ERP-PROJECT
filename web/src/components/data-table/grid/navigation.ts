import type { GridPosition } from "./types";

export interface NavigationLimits {
  readonly rowCount: number;
  /** -1 si la case de sélection existe, sinon 0. */
  readonly minColumn: number;
  readonly maxColumn: number;
  readonly pageSize: number;
}

/** « ligne:colonne » dans `data-cell` (ligne -1 = en-tête, colonne -1 = case de sélection). */
export const cellId = ({ row, column }: GridPosition) => `${String(row)}:${String(column)}`;

export function parseCellId(id: string | undefined): GridPosition | null {
  const match = /^(-?\d+):(-?\d+)$/.exec(id ?? "");
  return match === null ? null : { row: Number(match[1]), column: Number(match[2]) };
}

/** Position suivante pour une touche de navigation, ou `null` si la touche n'en est pas une. */
export function navigate(
  { row, column }: GridPosition,
  key: string,
  ctrl: boolean,
  { rowCount, minColumn, maxColumn, pageSize }: NavigationLimits,
): GridPosition | null {
  const lastRow = rowCount - 1;
  const clampRow = (value: number) => Math.min(Math.max(value, -1), lastRow);
  const clampColumn = (value: number) => Math.min(Math.max(value, minColumn), maxColumn);
  switch (key) {
    case "ArrowUp":
      return { row: clampRow(row - 1), column };
    case "ArrowDown":
      return { row: clampRow(row + 1), column };
    case "ArrowLeft":
      return { row, column: clampColumn(column - 1) };
    case "ArrowRight":
      return { row, column: clampColumn(column + 1) };
    case "Home":
      return ctrl ? { row: -1, column: minColumn } : { row, column: minColumn };
    case "End":
      return ctrl ? { row: lastRow, column: maxColumn } : { row, column: maxColumn };
    case "PageUp":
      return { row: row < 0 ? -1 : Math.max(0, row - pageSize), column };
    case "PageDown":
      return { row: clampRow(row + pageSize), column };
    default:
      return null;
  }
}
