// Tout ce qui vient du stockage est une donnée NON FIABLE (E7d-4.3). Ce module la ramène à des types sûrs :
// forme vérifiée champ par champ (jamais de copie aveugle), colonnes inconnues écartées, filtres et tris relus par
// les validateurs d'E7a (et ceux du contrat D3 en mode serveur). Un élément fautif est écarté et compté ; le reste
// reste utilisable. Aucun accès au stockage, au DOM ni à React : fonctions pures.
import {
  filterRows,
  MAX_FILTERS,
  MAX_IN_VALUES,
  MAX_SORT_TERMS,
  sortRows,
  toListQuery,
  type ColumnDef,
  type FilterOp,
  type FilterSpec,
  type ServerField,
  type SortSpec,
  type TableLanguage,
} from "../core";
import { normalizeLayout } from "../columns/state";
import type { ColumnLayout, ColumnSetting, ManagedColumn } from "../columns/types";
import type { GridMode } from "../grid/types";

import { cleanName, sameName } from "./model";
import {
  EMPTY_VIEWS,
  MAX_STORED_STRING,
  MAX_VIEWS_PER_TABLE,
  VIEW_SCHEMA_VERSION,
  type SavedView,
  type Validated,
  type ValidationIssue,
  type ViewsDocument,
} from "./types";

export interface ValidationContext<Row> {
  /** Toutes les colonnes déclarées (affichées ou non). */
  readonly columns: readonly ManagedColumn<Row>[];
  readonly mode: GridMode;
  readonly serverFields: readonly ServerField[];
  readonly language: TableLanguage;
  readonly maxViews?: number;
}

type Issues = Partial<Record<ValidationIssue, number>>;
const count = (issues: Issues, issue: ValidationIssue) => {
  issues[issue] = (issues[issue] ?? 0) + 1;
};

const isRecord = (value: unknown): value is Readonly<Record<string, unknown>> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const own = (record: Readonly<Record<string, unknown>>, key: string): unknown => (Object.hasOwn(record, key) ? record[key] : undefined);

const OPS: ReadonlySet<string> = new Set<FilterOp>(["eq", "ne", "in", "contains", "startswith", "gt", "gte", "lt", "lte", "between", "empty", "notempty"]);
const ID = /^[A-Za-z0-9_-]{1,64}$/;
const shortString = (value: unknown): value is string => typeof value === "string" && value.length <= MAX_STORED_STRING;

// --- mise en page -------------------------------------------------------------------------------------

/** Mise en page lue du stockage (largeurs, masquées, figées) ramenée aux colonnes déclarées. */
export function validateLayout<Row>(data: unknown, columns: readonly ManagedColumn<Row>[]): Validated<ColumnLayout> {
  const issues: Issues = {};
  if (data === undefined || data === null) return { value: {}, issues };
  if (!isRecord(data)) {
    count(issues, "document_invalid");
    return { value: {}, issues };
  }
  const entries: [string, ColumnSetting][] = [];
  for (const [id, raw] of Object.entries(data)) {
    if (!columns.some((column) => column.id === id)) {
      count(issues, "column_unknown");
      continue;
    }
    if (!isRecord(raw)) {
      count(issues, "setting_invalid");
      continue;
    }
    const width = own(raw, "width");
    const hidden = own(raw, "hidden");
    const frozen = own(raw, "frozen");
    const good = (width === undefined || (typeof width === "number" && Number.isFinite(width))) && (hidden === undefined || typeof hidden === "boolean") && (frozen === undefined || typeof frozen === "boolean");
    if (!good) count(issues, "setting_invalid");
    // Un champ invalide est écarté seul ; les autres champs de la colonne restent.
    entries.push([
      id,
      {
        ...(typeof width === "number" && Number.isFinite(width) ? { width } : {}),
        ...(hidden === true ? { hidden: true } : {}),
        ...(frozen === true ? { frozen: true } : {}),
      },
    ]);
  }
  return { value: normalizeLayout(columns, Object.fromEntries(entries)), issues };
}

// --- tri et filtres -----------------------------------------------------------------------------------

function readSort(raw: unknown): SortSpec | null {
  if (!isRecord(raw)) return null;
  const columnId = own(raw, "columnId");
  const direction = own(raw, "direction");
  return shortString(columnId) && (direction === "asc" || direction === "desc") ? { columnId, direction } : null;
}

function readFilter(raw: unknown): FilterSpec | null {
  if (!isRecord(raw)) return null;
  const columnId = own(raw, "columnId");
  const op = own(raw, "op");
  const value = own(raw, "value");
  if (!shortString(columnId) || typeof op !== "string" || !OPS.has(op)) return null;
  const shape =
    value === null || shortString(value)
      ? value
      : Array.isArray(value) && value.length <= MAX_IN_VALUES && value.every(shortString)
        ? (value as readonly string[])
        : undefined;
  return shape === undefined ? null : { columnId, op: op as FilterOp, value: shape };
}

/** Un choix d'une liste fermée qui n'existe plus ne doit pas filtrer tout en silence : le filtre est écarté (E7d, A-12). */
function optionsStillExist<Row>(columns: readonly ManagedColumn<Row>[], filter: FilterSpec): boolean {
  const column = columns.find((candidate) => candidate.id === filter.columnId);
  if (column?.type !== "enum" || column.options === undefined || filter.value === null) return true;
  const known = new Set(column.options.map((option) => option.value));
  return (typeof filter.value === "string" ? [filter.value] : filter.value).every((value) => known.has(value));
}

/** Tri et filtres relus un par un ; un élément est gardé seulement si la liste déjà gardée plus lui reste valide. */
export function validateQuery<Row>(
  rawSort: unknown,
  rawFilters: unknown,
  context: ValidationContext<Row>,
): Validated<{ readonly sort: readonly SortSpec[]; readonly filters: readonly FilterSpec[] }> {
  const { columns, mode, serverFields, language } = context;
  const defs: readonly ColumnDef<Row>[] = columns;
  const issues: Issues = {};
  const sortOk = (list: readonly SortSpec[]) =>
    list.length <= MAX_SORT_TERMS && sortRows([], defs, list, language).ok && (mode === "local" || toListQuery(list, [], serverFields).ok);
  const filtersOk = (list: readonly FilterSpec[]) =>
    list.length <= MAX_FILTERS && filterRows([], defs, list, language).ok && (mode === "local" || toListQuery([], list, serverFields).ok);

  const sort: SortSpec[] = [];
  for (const raw of Array.isArray(rawSort) ? (rawSort as unknown[]).slice(0, MAX_SORT_TERMS * 4) : []) {
    const term = readSort(raw);
    if (term === null) count(issues, "sort_invalid");
    else if (!columns.some((column) => column.id === term.columnId)) count(issues, "column_unknown");
    else if (sortOk([...sort, term])) sort.push(term);
    else count(issues, "sort_invalid");
  }
  const filters: FilterSpec[] = [];
  for (const raw of Array.isArray(rawFilters) ? (rawFilters as unknown[]).slice(0, MAX_FILTERS * 4) : []) {
    const filter = readFilter(raw);
    if (filter === null) count(issues, "filter_invalid");
    else if (!columns.some((column) => column.id === filter.columnId)) count(issues, "column_unknown");
    else if (optionsStillExist(columns, filter) && filtersOk([...filters, filter])) filters.push(filter);
    else count(issues, "filter_invalid");
  }
  return { value: { sort, filters }, issues };
}

// --- vues ---------------------------------------------------------------------------------------------

function mergeIssues(target: Issues, source: Issues): void {
  for (const [key, amount] of Object.entries(source)) {
    target[key as ValidationIssue] = (target[key as ValidationIssue] ?? 0) + amount;
  }
}

/** Document de vues lu du stockage. Version inconnue ou forme illisible : document écarté (aucune vue), signalé. */
export function validateViews<Row>(data: unknown, context: ValidationContext<Row>): Validated<ViewsDocument> {
  const issues: Issues = {};
  if (data === undefined || data === null) return { value: EMPTY_VIEWS, issues };
  if (!isRecord(data) || !Array.isArray(own(data, "views"))) {
    count(issues, "document_invalid");
    return { value: EMPTY_VIEWS, issues };
  }
  if (own(data, "v") !== VIEW_SCHEMA_VERSION) {
    count(issues, "version_unknown");
    return { value: EMPTY_VIEWS, issues };
  }
  const max = context.maxViews ?? MAX_VIEWS_PER_TABLE;
  const views: SavedView[] = [];
  for (const raw of own(data, "views") as unknown[]) {
    if (views.length >= max) {
      count(issues, "view_limit");
      continue;
    }
    if (!isRecord(raw)) {
      count(issues, "view_invalid");
      continue;
    }
    const id = own(raw, "id");
    const name = typeof own(raw, "name") === "string" ? cleanName(own(raw, "name") as string) : null;
    if (typeof id !== "string" || !ID.test(id) || name === null || !name.ok) {
      count(issues, "view_invalid");
      continue;
    }
    if (views.some((view) => view.id === id || sameName(view.name, name.value))) {
      count(issues, "view_duplicate");
      continue;
    }
    const layout = validateLayout(own(raw, "layout"), context.columns);
    const query = validateQuery(own(raw, "sort"), own(raw, "filters"), context);
    mergeIssues(issues, layout.issues);
    mergeIssues(issues, query.issues);
    views.push({ id, name: name.value, layout: layout.value, sort: query.value.sort, filters: query.value.filters });
  }
  const wanted = own(data, "defaultId");
  const defaultId = typeof wanted === "string" && views.some((view) => view.id === wanted) ? wanted : null;
  if (wanted !== null && wanted !== undefined && defaultId === null) count(issues, "setting_invalid");
  return { value: { views, defaultId }, issues };
}

export const totalIssues = (issues: Issues): number => Object.values(issues).reduce<number>((sum, amount) => sum + amount, 0);
