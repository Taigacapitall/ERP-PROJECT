// Filtres et tris qui portent sur des colonnes NON affichées (E7d) : ils restent appliqués, il faut le signaler.
import type { FilterSpec, SortSpec } from "../core";

export interface HiddenQuery {
  readonly filters: readonly FilterSpec[];
  readonly sort: readonly SortSpec[];
}

export function hiddenQuery(
  displayedIds: readonly string[],
  query: { readonly sort: readonly SortSpec[]; readonly filters: readonly FilterSpec[] },
): HiddenQuery {
  const shown = new Set(displayedIds);
  return {
    filters: query.filters.filter((filter) => !shown.has(filter.columnId)),
    sort: query.sort.filter((term) => !shown.has(term.columnId)),
  };
}
