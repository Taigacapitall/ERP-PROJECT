import { LOAD_THRESHOLD } from "./metrics";

export interface LoadMoreInput {
  readonly hasMore: boolean;
  readonly loading: boolean;
  readonly rowCount: number;
  /** Dernière ligne visible (hors marge de rendu). */
  readonly lastIndex: number;
  /** Curseur de la page suivante (ou, à défaut, nombre de lignes). */
  readonly key: string;
  /** Dernière clé déjà demandée. */
  readonly requestedKey: string | null;
}

/** Jamais sans suite, pendant un chargement, sans ligne, ni deux fois pour la même clé. */
export function shouldLoadMore(input: LoadMoreInput): boolean {
  const { hasMore, loading, rowCount, lastIndex, key, requestedKey } = input;
  if (!hasMore || loading || rowCount === 0 || key === requestedKey) return false;
  return lastIndex >= rowCount - LOAD_THRESHOLD;
}
