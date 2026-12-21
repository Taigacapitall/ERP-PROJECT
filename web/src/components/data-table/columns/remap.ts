// Cellule active quand l'ensemble des colonnes affichées change (E7d) : on suit la colonne par son identifiant,
// jamais par son rang. Pur.

/**
 * Nouvel index de la colonne active. `-1` (case de sélection) reste `-1`. Si la colonne a disparu, on prend la plus
 * proche qui subsiste : à droite d'abord (comme un tableur qui supprime une colonne), puis à gauche.
 */
export function remapColumnIndex(previous: readonly string[], next: readonly string[], index: number): number {
  if (index < 0) return index;
  const last = Math.max(next.length - 1, 0);
  const id = previous[index];
  if (id === undefined) return Math.min(index, last);
  const same = next.indexOf(id);
  if (same !== -1) return same;
  for (let distance = 1; distance < previous.length; distance += 1) {
    for (const candidate of [previous[index + distance], previous[index - distance]]) {
      const found = candidate === undefined ? -1 : next.indexOf(candidate);
      if (found !== -1) return found;
    }
  }
  return 0;
}

export function sameIds(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((id, index) => id === b[index]);
}
