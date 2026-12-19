// Grille de données (E7b). Le noyau (E7a) reste dans `./core`.
export { DataTable } from "./DataTable";
export type {
  CellContext,
  DataTableProps,
  GridColumn,
  GridMode,
  GridPosition,
  QueryChange,
  QueryState,
} from "./grid/types";
// Édition, plage, copie et collage (E7c).
export { DEFAULT_PASTE_CONFIRM_ABOVE } from "./edit/types";
export type { CommitHandler, CommitOutcome, EditCode, EditProps, RowChange, RowOutcome } from "./edit/types";
