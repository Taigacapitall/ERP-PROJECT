/**
 * État de la connexion VUE par l'application : « joignable » tant que le serveur répond (même par une erreur
 * HTTP), « perdue » après une panne réseau. Petit store lisible par `useSyncExternalStore`. Il ne sonde jamais le
 * serveur : toute requête authentifiée renouvelle l'inactivité de la session, un sondage la garderait ouverte.
 */
export interface ConnectionStore {
  /** `true` : joignable (état initial : ce que dit le navigateur). */
  readonly get: () => boolean;
  readonly set: (reachable: boolean) => void;
  readonly subscribe: (listener: () => void) => () => void;
}

export function createConnectionStore(initial: boolean = readNavigatorOnline()): ConnectionStore {
  let reachable = initial;
  const listeners = new Set<() => void>();
  return {
    get: () => reachable,
    set: (next) => {
      if (next === reachable) {
        return;
      }
      reachable = next;
      listeners.forEach((listener) => {
        listener();
      });
    },
    subscribe: (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}

function readNavigatorOnline(): boolean {
  // Hors d'un navigateur (Node), `onLine` n'existe pas : on suppose joignable.
  return typeof navigator === "undefined" || (navigator as { onLine?: boolean }).onLine !== false;
}
