import type { CacheState } from "./model";

/**
 * Stockage local abstrait (H-2) : UN document, lu et réécrit d'un seul bloc. `update` est ATOMIQUE (plusieurs
 * onglets) et sa fonction est synchrone ; rendre `null` efface tout.
 */
export interface LocalStore {
  read(): Promise<unknown>;
  update(change: (current: unknown) => CacheState | null): Promise<void>;
  /** Dernier recours quand `update` échoue : détruire le stockage. */
  destroy(): Promise<void>;
}

export function createMemoryStore(initial: unknown = null): LocalStore {
  let value: unknown = initial;
  return {
    read: () => Promise.resolve(structuredCloneSafe(value)),
    update: (change) => {
      try {
        value = structuredCloneSafe(change(structuredCloneSafe(value)));
        return Promise.resolve();
      } catch (error) {
        return Promise.reject(error instanceof Error ? error : new Error("store_failed"));
      }
    },
    destroy: () => {
      value = null;
      return Promise.resolve();
    },
  };
}

function structuredCloneSafe(value: unknown): unknown {
  return value === null || value === undefined ? null : (JSON.parse(JSON.stringify(value)) as unknown);
}
