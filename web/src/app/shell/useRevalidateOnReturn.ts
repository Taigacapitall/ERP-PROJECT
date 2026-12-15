import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { useApi } from "@/app/api-context";
import { revalidateSession } from "@/features/auth/session/actions";

/** Écart minimal entre deux relectures : absorbe les événements en double (visibilité + focus arrivent ensemble). */
export const REVALIDATION_GAP_MS = 5_000;

/**
 * Relit la session quand l'onglet revient au premier plan (ou quand le réseau revient). Le cookie de session est
 * PARTAGÉ entre les onglets : un autre onglet a pu changer d'entreprise, de compte ou se déconnecter. Pas de
 * sondage périodique : toute requête authentifiée renouvelle l'inactivité, un sondage garderait la session ouverte.
 */
export function useRevalidateOnReturn(gapMs: number = REVALIDATION_GAP_MS): void {
  const api = useApi();
  const queryClient = useQueryClient();
  useEffect(() => {
    let lastRun = Date.now();
    const run = () => {
      if (document.visibilityState === "hidden") {
        return;
      }
      const now = Date.now();
      if (now - lastRun < gapMs) {
        return;
      }
      lastRun = now;
      void revalidateSession(queryClient, api);
    };
    document.addEventListener("visibilitychange", run);
    window.addEventListener("focus", run);
    window.addEventListener("online", run);
    return () => {
      document.removeEventListener("visibilitychange", run);
      window.removeEventListener("focus", run);
      window.removeEventListener("online", run);
    };
  }, [api, queryClient, gapMs]);
}
