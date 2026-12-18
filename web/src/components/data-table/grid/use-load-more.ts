import { useCallback, useEffect, useRef } from "react";

import { shouldLoadMore } from "./load-more";
import { useStableCallback } from "./use-stable-callback";

interface Options {
  readonly hasMore: boolean;
  readonly loading: boolean;
  readonly rowCount: number;
  readonly lastIndex: number;
  readonly cursor: string | null | undefined;
  readonly onLoadMore: (() => void) | undefined;
}

/**
 * Chargement automatique, au plus une fois par curseur. `request` (le bouton) peut relancer après un échec ;
 * `reset` oublie le curseur demandé quand le tri ou les filtres changent.
 */
export function useLoadMore({ hasMore, loading, rowCount, lastIndex, cursor, onLoadMore }: Options) {
  const requested = useRef<string | null>(null);
  const key = cursor ?? String(rowCount);
  const fire = useStableCallback(() => {
    requested.current = key;
    onLoadMore?.();
  });
  useEffect(() => {
    if (onLoadMore === undefined) return;
    if (shouldLoadMore({ hasMore, loading, rowCount, lastIndex, key, requestedKey: requested.current })) fire();
  }, [hasMore, loading, rowCount, lastIndex, key, onLoadMore, fire]);
  const request = useStableCallback(() => {
    if (hasMore && !loading) fire();
  });
  const reset = useCallback(() => {
    requested.current = null;
  }, []);
  return { request, reset };
}
