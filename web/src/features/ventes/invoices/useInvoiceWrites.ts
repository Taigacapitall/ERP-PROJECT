import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { versionFromEtag } from "@/api/concurrency";
import type { ApiProblem } from "@/api/problem";
import { useApi } from "@/app/api-context";

import { deleteDraftInvoice, issueInvoice, type WriteResult } from "../api";
import { useIntent } from "../hooks/useIntent";
import { useVentesAccess } from "../hooks/useVentesAccess";

import { invalidateInvoiceData, invoiceDetailKey } from "./refresh";

export interface InvoiceWriteCallbacks {
  readonly onIssued: () => void;
  readonly onDeleted: () => void;
}

/** Émission et suppression d'un brouillon. Les appels réseau restent dans `api.ts` (C-11). */
export function useInvoiceWrites(invoiceId: string, etag: string | null, callbacks: InvoiceWriteCallbacks) {
  const api = useApi();
  const queryClient = useQueryClient();
  const { entrepriseId } = useVentesAccess();
  const intent = useIntent();
  const inFlight = useRef(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<ApiProblem | null>(null);
  const version = versionFromEtag(etag);
  const detailKey = invoiceDetailKey(entrepriseId, invoiceId);

  const run = async (write: () => Promise<WriteResult<unknown>>, onSuccess: () => void) => {
    if (inFlight.current) return; // double clic : une seule requête
    inFlight.current = true;
    setBusy(true);
    setProblem(null);
    try {
      const result = await write();
      if (result.ok) {
        intent.done();
        onSuccess();
      } else {
        setProblem(result.problem);
        // Réponse définitive du serveur : nouvelle intention. Coupure, 5xx ou « en cours » : même clé (C-8).
        const retriable =
          result.problem.status === 0 || result.problem.status >= 500 || result.problem.code === "idempotency_in_progress";
        if (!retriable) intent.done();
        void queryClient.invalidateQueries({ queryKey: detailKey });
        invalidateInvoiceData(queryClient, entrepriseId);
      }
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  };

  const issue = () =>
    run(
      () => issueInvoice(api, { id: invoiceId, idempotencyKey: intent.forPayload({ issue: invoiceId, version }).idempotencyKey }),
      () => {
        void queryClient.invalidateQueries({ queryKey: detailKey });
        invalidateInvoiceData(queryClient, entrepriseId);
        callbacks.onIssued();
      },
    );

  const remove = () => {
    if (version === null) return Promise.resolve();
    return run(
      () => deleteDraftInvoice(api, { id: invoiceId, version }),
      () => {
        // Pas de relecture du détail supprimé (404).
        queryClient.removeQueries({ queryKey: detailKey });
        invalidateInvoiceData(queryClient, entrepriseId);
        callbacks.onDeleted();
      },
    );
  };

  return { issue, remove, busy, problem, canRemove: version !== null };
}
