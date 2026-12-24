import { notifyManager, useQueryClient } from "@tanstack/react-query";
import { useCallback, useSyncExternalStore } from "react";

import type { InvoiceSummary } from "../api";
import { useInvoiceSummaries } from "../hooks/useInvoiceSummaries";
import { useVentesAccess } from "../hooks/useVentesAccess";
import { ventesKey } from "../keys";

export type SummaryStatus = "pending" | "ready" | "unavailable";

export interface SummaryState {
  readonly get: (id: string) => InvoiceSummary | undefined;
  /** `unavailable` : le lot a échoué, ou le serveur ne connaît pas l'identifiant. */
  readonly status: (id: string) => SummaryStatus;
  readonly failed: boolean;
  readonly retry: () => void;
}

/** Résumés des factures (C-1) avec leur avancement, lu dans le cache : jamais de « … » sans fin après un échec. */
export function useSummaryState(ids: readonly string[]): SummaryState {
  const queryClient = useQueryClient();
  const { entrepriseId } = useVentesAccess();
  const summaries = useInvoiceSummaries(ids);

  const subscribe = useCallback(
    (listener: () => void) => queryClient.getQueryCache().subscribe(notifyManager.batchCalls(listener)),
    [queryClient],
  );
  // Une chaîne : valeur stable tant que rien ne change, exigée par `useSyncExternalStore`.
  const signature = useSyncExternalStore(subscribe, () =>
    ids
      .map((id) => {
        const state = queryClient.getQueryState(ventesKey(entrepriseId, "invoice-summary", id));
        return state?.status === "error" ? "e" : state?.status === "success" ? "s" : "p";
      })
      .join(""),
  );

  const status = useCallback(
    (id: string): SummaryStatus => {
      if (summaries.has(id)) return "ready";
      const mark = signature[ids.indexOf(id)];
      return mark === "e" || mark === "s" ? "unavailable" : "pending";
    },
    [summaries, signature, ids],
  );
  const get = useCallback((id: string) => summaries.get(id), [summaries]);
  const retry = useCallback(() => {
    void queryClient.refetchQueries({
      queryKey: ventesKey(entrepriseId, "invoice-summary"),
      predicate: (query) => query.state.status === "error",
    });
  }, [queryClient, entrepriseId]);

  return { get, status, failed: signature.includes("e"), retry };
}
