import { useSyncExternalStore } from "react";
import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";

import { activateUpdate, getPwaState, subscribePwa } from "./store";

function subscribeNetwork(listener: () => void): () => void {
  window.addEventListener("online", listener);
  window.addEventListener("offline", listener);
  return () => {
    window.removeEventListener("online", listener);
    window.removeEventListener("offline", listener);
  };
}

/** Bandeaux présents sur toutes les pages, y compris la connexion et l'échec de démarrage. */
export function PwaBanners() {
  const { t } = useTranslation();
  const online = useSyncExternalStore(subscribeNetwork, () => navigator.onLine, () => true);
  const { updateReady } = useSyncExternalStore(subscribePwa, getPwaState, getPwaState);
  return (
    <>
      {!online && (
        <p role="status" className="m-3 rounded-carte border border-dashed border-noir-75 bg-blanc px-4 py-2 text-noir-75">
          {t("pwa.offline")}
        </p>
      )}
      {updateReady && (
        <div role="status" className="m-3 flex flex-wrap items-center gap-3 rounded-carte border border-filet bg-surface px-4 py-2 shadow-carte">
          <span className="mr-auto">{t("pwa.update.ready")}</span>
          <Button variant="contour" onClick={activateUpdate}>
            {t("pwa.update.action")}
          </Button>
        </div>
      )}
    </>
  );
}
