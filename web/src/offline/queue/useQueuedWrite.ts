// Ce que les trois formulaires utilisent : enregistrer sur l'appareil avec la MÊME clé que l'envoi en ligne.
import type { AddResult, OperationKind } from "@vorpal/offline-core";
import { useRef } from "react";

import type { ApiProblem } from "@/api/problem";
import type { Intent } from "@/features/ventes/hooks/useIntent";

import { useOfflineMode } from "../context";

import { useQueueService } from "./context";

const UNSENT = new Set([0, 502, 503, 504]);

export function useQueuedWrite(kind: OperationKind) {
  const service = useQueueService();
  const { disconnected } = useOfflineMode();
  /** Clés pour lesquelles un envoi direct a été tenté. */
  const tried = useRef(new Set<string>());
  return {
    /** Hors ligne avéré : le formulaire enregistre au lieu d'envoyer. */
    queueing: service !== null && disconnected,
    attempted(intent: Intent): void {
      tried.current.add(intent.idempotencyKey);
    },
    /** Envoi direct resté sans réponse : proposer « envoyer plus tard ». */
    canDefer: (problem: ApiProblem | null): boolean => service !== null && problem !== null && UNSENT.has(problem.status),
    save(intent: Intent, payload: object, label: string): Promise<AddResult> {
      if (service === null) return Promise.resolve("storage");
      return service.add({
        kind,
        entityId: intent.id,
        idempotencyKey: intent.idempotencyKey,
        body: payload as Record<string, unknown>,
        label,
        sent: tried.current.has(intent.idempotencyKey),
      });
    },
  };
}
