// Plan d'écriture d'un collage ou d'un effacement (E7c-3) : TOUT OU RIEN sur la FORME. Rien n'est écrit ici ;
// le plan sort en changements regroupés par ligne, ou en liste d'erreurs (ligne, colonne, code).
import {
  cellValue,
  planPaste,
  type CellPosition,
  type CellValue,
  type TableLanguage,
  type TsvLimits,
} from "../core";
import type { GridColumn } from "../grid/types";

import type { Bounds } from "./range";
import type { EditCode, RowChange } from "./types";
import { sameValue, wireValue } from "./value";

/** Au plus ce nombre d'erreurs est conservé dans le plan (le total reste exact dans `issueCount`). */
export const MAX_LISTED_ISSUES = 200;

export interface PasteIssue {
  /** Index dans les lignes affichées (à partir de 0). */
  readonly row: number;
  readonly column: number;
  readonly columnId: string | null;
  readonly code: EditCode;
}

export interface EditPlan {
  readonly changes: readonly RowChange[];
  /** Cellules dont la valeur change réellement (celles qui sont déjà égales ne sont pas renvoyées). */
  readonly cellCount: number;
  readonly unchangedCount: number;
}

export type PlanOutcome =
  | { readonly ok: true; readonly plan: EditPlan }
  | {
      readonly ok: false;
      /** Échec global (collage trop gros, guillemet non refermé) ; `null` si seules des cellules sont refusées. */
      readonly code: EditCode | null;
      readonly issues: readonly PasteIssue[];
      readonly issueCount: number;
    };

export interface PlanContext<Row> {
  readonly rows: readonly Row[];
  readonly columns: readonly GridColumn<Row>[];
  readonly getRowId: (row: Row) => string;
  readonly getRowVersion?: (row: Row) => string | null;
}

interface Candidate {
  readonly row: number;
  readonly column: number;
  readonly result: { readonly ok: true; readonly value: CellValue } | { readonly ok: false; readonly code: EditCode };
}

/** Regroupe par ligne (ordre d'affichage) ; refuse tout si une seule cellule est refusée. */
function assemble<Row>(candidates: readonly Candidate[], context: PlanContext<Row>): PlanOutcome {
  const { rows, columns, getRowId, getRowVersion } = context;
  const issues: PasteIssue[] = [];
  let issueCount = 0;
  const grouped = new Map<number, Record<string, string | null>>();
  let cellCount = 0;
  let unchangedCount = 0;
  for (const { row, column, result } of candidates) {
    const target = columns[column];
    const source = rows[row];
    if (!result.ok || target === undefined || source === undefined) {
      issueCount += 1;
      if (issues.length < MAX_LISTED_ISSUES) {
        issues.push({ row, column, columnId: target?.id ?? null, code: result.ok ? "paste_out_of_range" : result.code });
      }
      continue;
    }
    if (sameValue(result.value, cellValue(target, source))) {
      unchangedCount += 1;
      continue;
    }
    const values = grouped.get(row) ?? {};
    values[target.id] = wireValue(result.value);
    grouped.set(row, values);
    cellCount += 1;
  }
  if (issueCount > 0) return { ok: false, code: null, issues, issueCount };
  const changes = [...grouped.entries()]
    .sort(([a], [b]) => a - b)
    .flatMap(([index, values]): RowChange[] => {
      const source = rows[index];
      return source === undefined ? [] : [{ rowId: getRowId(source), version: getRowVersion?.(source) ?? null, values }];
    });
  return { ok: true, plan: { changes, cellCount, unchangedCount } };
}

export interface PasteContext<Row> extends PlanContext<Row> {
  readonly language: TableLanguage;
  /** Coin haut-gauche de la plage active (ou la cellule active). Une seule cellule collée = une seule cellule (E7c-7). */
  readonly anchor: CellPosition;
  readonly limits?: TsvLimits;
}

/** Plan d'un collage : `planPaste` (E7a) décide de la forme, E7c y ajoute `not_clearable` et `paste_out_of_range`. */
export function planEdits<Row>(text: string, context: PasteContext<Row>): PlanOutcome {
  const { rows, columns, language, anchor, limits } = context;
  const planned = planPaste(text, { rows, columns, language, anchor, ...(limits === undefined ? {} : { limits }) });
  if (!planned.ok) return { ok: false, code: planned.code, issues: [], issueCount: 0 };
  const candidates = planned.value.cells.map((cell): Candidate => {
    const { result } = cell;
    if (!result.ok) {
      return { row: cell.row, column: cell.column, result: { ok: false, code: result.code === "out_of_bounds" ? "paste_out_of_range" : result.code } };
    }
    const column = columns[cell.column];
    if (result.value.kind === "empty" && column?.clearable !== true) {
      return { row: cell.row, column: cell.column, result: { ok: false, code: "not_clearable" } };
    }
    return { row: cell.row, column: cell.column, result: { ok: true, value: result.value } };
  });
  return assemble(candidates, context);
}

/** Plan d'un effacement (Suppr, Retour arrière) sur une plage : refusé tant qu'une colonne n'est pas `clearable`. */
export function planClear<Row>(bounds: Bounds, context: PlanContext<Row>): PlanOutcome {
  const candidates: Candidate[] = [];
  for (let row = bounds.top; row <= bounds.bottom; row += 1) {
    for (let column = bounds.left; column <= bounds.right; column += 1) {
      const target = context.columns[column];
      const result: Candidate["result"] =
        target?.editable !== true
          ? { ok: false, code: "read_only_cell" }
          : target.clearable === true
            ? { ok: true, value: { kind: "empty" } }
            : { ok: false, code: "not_clearable" };
      candidates.push({ row, column, result });
    }
  }
  return assemble(candidates, context);
}
