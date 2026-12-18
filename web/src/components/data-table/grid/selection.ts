// Sélection de lignes : fonctions pures sur des ensembles d'identifiants ; l'entrée n'est jamais modifiée.
export type SelectionState = "none" | "some" | "all";

export function toggleRow(selection: ReadonlySet<string>, id: string): ReadonlySet<string> {
  const next = new Set(selection);
  if (!next.delete(id)) next.add(id);
  return next;
}

/** Sélectionne toutes les lignes entre deux positions de `ids`, bornes comprises, dans les deux sens. */
export function selectRange(
  selection: ReadonlySet<string>,
  ids: readonly string[],
  from: number,
  to: number,
): ReadonlySet<string> {
  const next = new Set(selection);
  for (const id of ids.slice(Math.min(from, to), Math.max(from, to) + 1)) next.add(id);
  return next;
}

/** Tout est sélectionné : on retire les lignes affichées ; sinon on les ajoute. Les autres sont gardées. */
export function toggleAll(selection: ReadonlySet<string>, ids: readonly string[]): ReadonlySet<string> {
  const next = new Set(selection);
  if (selectionState(selection, ids) === "all") {
    for (const id of ids) next.delete(id);
  } else {
    for (const id of ids) next.add(id);
  }
  return next;
}

export function selectionState(selection: ReadonlySet<string>, ids: readonly string[]): SelectionState {
  const count = ids.filter((id) => selection.has(id)).length;
  if (count === 0) return "none";
  return count === ids.length ? "all" : "some";
}
