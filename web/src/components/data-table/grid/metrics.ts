import { px } from "./geometry";
import type { GridColumn } from "./types";

// Valeurs de la maquette 03 : ligne dense 32 px, en-tête 38 px.
export const ROW_HEIGHT = 32;
export const HEADER_HEIGHT = 38;
export const SELECT_WIDTH = 40;
export const MIN_COLUMN_WIDTH = 128;
export const OVERSCAN = 5;
/** On demande la page suivante quand la fenêtre approche de la fin de ce nombre de lignes. */
export const LOAD_THRESHOLD = 10;
export const DEFAULT_VIEWPORT = { height: 480, width: 960 } as const;

/** Gabarit CSS des colonnes, partagé par l'en-tête et chaque ligne, et largeur minimale du tableau. */
export function layout<Row>(
  columns: readonly GridColumn<Row>[],
  selectable: boolean,
): { readonly template: string; readonly minWidth: number } {
  const parts = columns.map((column) =>
    column.width === undefined ? `minmax(${px(MIN_COLUMN_WIDTH)},1fr)` : px(column.width),
  );
  const widths = columns.map((column) => column.width ?? MIN_COLUMN_WIDTH);
  if (selectable) {
    parts.unshift(px(SELECT_WIDTH));
    widths.unshift(SELECT_WIDTH);
  }
  return { template: parts.join(" "), minWidth: widths.reduce((sum, width) => sum + width, 0) };
}
