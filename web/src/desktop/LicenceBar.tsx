// J6 : état de la licence et mise à jour. L'interdiction d'écrire est faite par Rust, pas ici.
import { useCallback, useEffect, useRef, useState } from "react";
import type { i18n as I18n } from "i18next";

import { Button } from "@/components/ui/button";

import type { Invoke } from "./bridge";
import { LICENCE_CHANGED } from "./events";

export interface LicenceStatus {
  readonly write: boolean;
  readonly reason:
    | "ok" | "absent" | "invalide" | "appareil" | "revoque" | "horloge" | "expire" | "lecture_seule" | "suspendu" | "cle_absente";
}

type Update = "disabled" | "none" | "installed" | "error";


export function LicenceBar({ invoke, i18n }: { readonly invoke: Invoke; readonly i18n: I18n }) {
  const [status, setStatus] = useState<LicenceStatus | null>(null);
  const [update, setUpdate] = useState<Update | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [, setLanguage] = useState(i18n.language);
  const running = useRef<Promise<LicenceStatus | null> | null>(null);
  const again = useRef(false);

  // J6c : un seul appel à la fois. Une demande reçue pendant un appel en relance un seul après lui, pour ne pas
  // manquer un changement survenu entre-temps.
  const sync = useCallback(() => {
    again.current = true;
    running.current ??= (async () => {
      let last: LicenceStatus | null = null;
      while (again.current) {
        again.current = false;
        try {
          // Appel différé d'un tour : `running` est toujours renseigné avant sa remise à zéro.
          last = (await Promise.resolve().then(() => invoke("licence_sync"))) as LicenceStatus;
          setStatus(last);
        } catch {
          // Rust continue d'appliquer la règle : on garde le dernier état affiché.
          last = null;
        }
      }
      running.current = null;
      return last;
    })();
    return running.current;
  }, [invoke]);

  useEffect(() => {
    // Aucun minuteur (règle du front) : retour sur la fenêtre, après chaque écriture, retour du réseau.
    const refresh = () => {
      setConfirmed(false);
      void sync();
    };
    window.addEventListener("focus", refresh);
    window.addEventListener(LICENCE_CHANGED, refresh);
    window.addEventListener("online", refresh);
    i18n.on("languageChanged", setLanguage);
    refresh();
    return () => {
      window.removeEventListener("focus", refresh);
      window.removeEventListener(LICENCE_CHANGED, refresh);
      window.removeEventListener("online", refresh);
      i18n.off("languageChanged", setLanguage);
    };
  }, [sync, i18n]);

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    await action();
    setBusy(false);
  };

  return (
    <div className="flex flex-wrap items-center gap-2 px-3 pt-2">
      {status?.write === false && (
        <p role="status" className="rounded-carte border border-dashed border-noir-75 bg-blanc px-4 py-2 text-noir-75">
          {i18n.t("desktop.readOnly")} {i18n.t(`desktop.licence.${status.reason}`)}
        </p>
      )}
      <Button
        variant="contour"
        disabled={busy}
        onClick={() =>
          void run(async () => {
            setConfirmed(false);
            setConfirmed((await sync())?.write === true);
          })
        }
      >
        {i18n.t("desktop.check")}
      </Button>
      {confirmed && status?.write === true && <p role="status">{i18n.t("desktop.licence.ok")}</p>}
      <Button
        variant="contour"
       
        disabled={busy}
        onClick={() =>
          void run(async () => {
            try {
              setUpdate((await invoke("update_install")) as Update);
            } catch {
              setUpdate("error");
            }
          })
        }
      >
        {i18n.t("desktop.update")}
      </Button>
      {update !== null && <p role="status">{i18n.t(`desktop.updates.${update}`)}</p>}
    </div>
  );
}
