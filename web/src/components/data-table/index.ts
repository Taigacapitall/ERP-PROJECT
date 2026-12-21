// Grille de données (E7b). Le noyau (E7a) reste dans `./core`.
export { DataTable } from "./DataTable";
export type {
  CellContext,
  ColumnResize,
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
// Colonnes, vues et export (E7d).
export { ManagedDataTable } from "./ManagedDataTable";
export type { ManagedDataTableProps } from "./ManagedDataTable";
export type { ColumnLayout, ColumnSetting, ManagedColumn } from "./columns/types";
export { MAX_FROZEN_COLUMNS, MAX_RESIZE_WIDTH, MIN_RESIZE_WIDTH } from "./columns/state";
export { createLocalViewStore, sessionViewStore } from "./views/local-store";
export { MAX_VIEWS_PER_TABLE, MAX_VIEW_NAME_LENGTH } from "./views/types";
export type { Retention, SavedView, StoreProblem, UserScope, ViewScope, ViewStore, ViewsDocument } from "./views/types";
export type { ExportErrorCode, ExportFile, ExportFormat, ExportHandler, ExportOutcome, ExportProps, ExportRequest, ExportScope } from "./export/types";
