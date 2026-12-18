import type { ColumnType, FilterOp, ServerField } from "../core";

import type { GridColumn, GridMode } from "./types";

export interface Capability {
  readonly sortable: boolean;
  /** Opérateurs proposés dans le panneau ; vide = pas de filtre sur cette colonne. */
  readonly ops: readonly FilterOp[];
}

const PANEL_OPS: Readonly<Record<ColumnType, readonly FilterOp[]>> = {
  text: ["contains", "startswith", "eq", "ne", "empty", "notempty"],
  amount: ["eq", "ne", "gt", "gte", "lt", "lte", "between", "empty", "notempty"],
  date: ["eq", "ne", "gt", "gte", "lt", "lte", "between", "empty", "notempty"],
  enum: ["eq", "ne", "in", "empty", "notempty"],
};

/** Opérateurs que D3 ne sait pas exprimer : `toListQuery` les refuse (`local_operator`). */
const LOCAL_ONLY: readonly FilterOp[] = ["between", "empty", "notempty"];

const fieldOf = (fields: readonly ServerField[], id: string) => fields.find((field) => field.name === id);

export function columnSortable<Row>(
  column: GridColumn<Row>,
  mode: GridMode,
  fields: readonly ServerField[],
): boolean {
  if (column.sortable === false) return false;
  return mode === "local" || fieldOf(fields, column.id)?.sortable === true;
}

export function filterOps<Row>(
  column: GridColumn<Row>,
  mode: GridMode,
  fields: readonly ServerField[],
): readonly FilterOp[] {
  if (column.filterable === false) return [];
  const base = PANEL_OPS[column.type];
  if (mode === "local") return base;
  const field = fieldOf(fields, column.id);
  if (field === undefined) return [];
  return base.filter((op) => field.ops.includes(op) && !LOCAL_ONLY.includes(op));
}

export function capabilities<Row>(
  columns: readonly GridColumn<Row>[],
  mode: GridMode,
  fields: readonly ServerField[],
): readonly Capability[] {
  return columns.map((column) => ({
    sortable: columnSortable(column, mode, fields),
    ops: filterOps(column, mode, fields),
  }));
}
