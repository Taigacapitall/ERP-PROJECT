import { useEffect, useSyncExternalStore } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { cn } from "@/lib/utils";

function subscribeToBrowserConnection(listener: () => void) {
  if (typeof window === "undefined") {
    return () => undefined;
  }
  window.addEventListener("online", listener);
  window.addEventListener("offline", listener);
  return () => {
    window.removeEventListener("online", listener);
    window.removeEventListener("offline", listener);
  };
}

function getBrowserConnection() {
  return typeof navigator === "undefined" || navigator.onLine;
}

/**
 * État de la connexion : « En ligne » ou « Connexion perdue ». Style ET libellé (jamais la couleur seule) : la
 * perte est en pointillé. Elle vient des réponses réelles du serveur et des événements du navigateur, pas d'un sondage.
 */
export function ConnectionPill() {
  const { t } = useTranslation();
  const { connection } = useApi();
  const apiReachable = useSyncExternalStore(connection.subscribe, connection.get, () => true);
  const browserReachable = useSyncExternalStore(subscribeToBrowserConnection, getBrowserConnection, () => true);
  const reachable = apiReachable && browserReachable;
  useEffect(() => {
    connection.set(getBrowserConnection());
    const online = () => {
      connection.set(true);
    };
    const offline = () => {
      connection.set(false);
    };
    window.addEventListener("online", online);
    window.addEventListener("offline", offline);
    return () => {
      window.removeEventListener("online", online);
      window.removeEventListener("offline", offline);
    };
  }, [connection]);
  return (
    <span
      role="status"
      className={cn(
        "inline-flex min-h-9 items-center justify-center gap-2 rounded-pilule border px-4 text-t-legende font-semibold",
        reachable
          ? "border-bordure-champ bg-surface text-titre"
          : "border-dashed border-noir-75 bg-blanc text-noir-75",
      )}
    >
      <span aria-hidden="true" className="size-2 shrink-0 rounded-full bg-current" />
      {reachable ? t("shell.connection.online") : t("shell.connection.offline")}
    </span>
  );
}
