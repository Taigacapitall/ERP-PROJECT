import type { SortSpec } from "../core";

export const MAX_SORT_TERMS = 3;

/**
 * Cycle d'une colonne : aucun, croissant, décroissant, aucun.
 * Sans `additive`, les autres colonnes sont abandonnées ; avec, elles sont gardées (au plus trois).
 */
export function toggleSort(
  sort: readonly SortSpec[],
  columnId: string,
  additive: boolean,
): readonly SortSpec[] {
  const index = sort.findIndex((term) => term.columnId === columnId);
  const current = sort[index];
  if (current === undefined) {
    if (!additive) return [{ columnId, direction: "asc" }];
    return sort.length >= MAX_SORT_TERMS ? sort : [...sort, { columnId, direction: "asc" }];
  }
  if (current.direction === "asc") {
    const flipped: SortSpec = { columnId, direction: "desc" };
    return additive ? sort.map((term, i) => (i === index ? flipped : term)) : [flipped];
  }
  return additive ? sort.filter((_, i) => i !== index) : [];
}
