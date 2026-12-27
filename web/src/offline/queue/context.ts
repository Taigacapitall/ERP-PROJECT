import { createContext, useCallback, useContext, useSyncExternalStore } from "react";

import type { QueueService, QueueSnapshot } from "./service";

export const QueueContext = createContext<QueueService | null>(null);

const EMPTY: QueueSnapshot = { operations: [], history: [], readable: true, sending: false, stopped: null, saved: 0, leaving: null };

export function useQueueService(): QueueService | null {
  const service = useContext(QueueContext);
  return service?.enabled === true ? service : null;
}

export function useQueueSnapshot(): QueueSnapshot {
  const service = useQueueService();
  const subscribe = useCallback((listener: () => void) => service?.subscribe(listener) ?? (() => undefined), [service]);
  return useSyncExternalStore(subscribe, () => service?.snapshot() ?? EMPTY);
}
