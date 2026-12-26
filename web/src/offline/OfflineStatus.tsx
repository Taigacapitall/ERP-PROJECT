import { useQueryClient } from "@tanstack/react-query";
import { MAX_OFFLINE_MS } from "@vorpal/offline-core";
import { useCallback, useEffect } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { OfflineBanner } from "@/components/ui/offline-banner";
import { revalidateSession, signOutLocally } from "@/features/auth/session/actions";
import { useSession } from "@/features/auth/session/context";
import { formatDateTime } from "@/lib/format";

import { useCacheState, useOfflineMode, useOfflineService } from "./context";

/** Bandeau « hors ligne, non synchronisé », nouvel essai, synchronisation au retour et fin des 12 heures. */
export function OfflineStatus() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const service = useOfflineService();
  const session = useSession();
  const { disconnected, unreachable } = useOfflineMode();
  const offline = disconnected || unreachable;
  const authenticated = session.status === "authenticated";
  const cached = useCacheState();
  const fromSnapshot = session.status === "authenticated" ? session.offline?.verifiedAt : undefined;
  // La limite de 12 heures vaut aussi pour un onglet resté ouvert qui perd le réseau.
  const verifiedAt = fromSnapshot ?? (authenticated && offline ? cached?.snapshot.verifiedAt : undefined);

  const retry = useCallback(() => {
    void revalidateSession(queryClient, api).then(() => service?.sync(true));
  }, [queryClient, api, service]);

  useEffect(() => {
    if (service?.enabled !== true || !authenticated) return undefined;
    const back = () => {
      if (document.visibilityState === "visible") void service.sync();
    };
    window.addEventListener("online", retry);
    document.addEventListener("visibilitychange", back);
    return () => {
      window.removeEventListener("online", retry);
      document.removeEventListener("visibilitychange", back);
    };
  }, [service, authenticated, retry]);

  useEffect(() => {
    if (verifiedAt === undefined) return undefined;
    const end = verifiedAt + MAX_OFFLINE_MS;
    const expire = () => {
      signOutLocally(queryClient, api, "expired");
    };
    const timer = setTimeout(expire, Math.max(0, end - Date.now()));
    // Après une mise en veille, un minuteur peut être en retard : on revérifie au retour.
    const check = () => {
      if (Date.now() >= end) expire();
    };
    document.addEventListener("visibilitychange", check);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", check);
    };
  }, [verifiedAt, queryClient, api]);

  if (service?.enabled !== true || !authenticated || !offline) return null;
  return (
    <div className="flex flex-col items-start gap-2">
      <OfflineBanner message={t("offline.banner")} />
      <div className="mx-3 flex flex-wrap items-center gap-3">
        {verifiedAt !== undefined && (
          <p className="text-t-legende text-texte-secondaire">
            {t("offline.verified", { date: formatDateTime(new Date(verifiedAt).toISOString(), i18n.language) })}
          </p>
        )}
        <Button variant="contour" onClick={retry}>
          {t("offline.retry")}
        </Button>
        <Button
          variant="contour"
          onClick={() => {
            service.wipe();
          }}
        >
          {t("offline.erase")}
        </Button>
      </div>
      <p className="mx-3 text-t-legende text-texte-secondaire">{t("offline.eraseNote")}</p>
    </div>
  );
}
