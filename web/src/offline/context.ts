import { createContext, useCallback, useContext, useEffect, useState, useSyncExternalStore } from "react";
import type { CacheState } from "@vorpal/offline-core";

import { useApi } from "@/app/api-context";
import { useSession } from "@/features/auth/session/context";

import type { OfflineService } from "./service";

export const OfflineContext = createContext<OfflineService | null>(null);

export function useOfflineService(): OfflineService | null {
  return useContext(OfflineContext);
}

function subscribeBrowser(listener: () => void): () => void {
  window.addEventListener("online", listener);
  window.addEventListener("offline", listener);
  return () => {
    window.removeEventListener("online", listener);
    window.removeEventListener("offline", listener);
  };
}

export interface OfflineMode {
  /** Session ouverte d'après l'instantané, ou navigateur hors ligne. */
  readonly disconnected: boolean;
  /** La dernière requête n'a pas atteint l'API. */
  readonly unreachable: boolean;
}

export function useOfflineMode(): OfflineMode {
  const session = useSession();
  const { connection } = useApi();
  const reachable = useSyncExternalStore(connection.subscribe, connection.get, () => true);
  const browser = useSyncExternalStore(subscribeBrowser, () => navigator.onLine, () => true);
  const snapshot = session.status === "authenticated" && session.offline !== undefined;
  return { disconnected: snapshot || !browser, unreachable: !reachable };
}

/** Contenu du cache, relu après chaque écriture. `undefined` : lecture en cours. */
export function useCacheState(): CacheState | null | undefined {
  const service = useOfflineService();
  const subscribe = useCallback((listener: () => void) => service?.subscribe(listener) ?? (() => undefined), [service]);
  const revision = useSyncExternalStore(subscribe, () => service?.revision() ?? 0);
  const [state, setState] = useState<CacheState | null | undefined>(undefined);
  useEffect(() => {
    let alive = true;
    void (service?.read() ?? Promise.resolve(null)).then((next) => {
      if (alive) setState(next);
    });
    return () => {
      alive = false;
    };
  }, [service, revision]);
  return state;
}
