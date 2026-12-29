// J6 : état de la licence et mise à jour. L'interdiction d'écrire est faite par Rust, pas ici.
import { useCallback, useEffect, useState } from "react";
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
  const [, setLanguage] = useState(i18n.language);

  const check = useCallback(
    async (command: "licence_status" | "licence_sync") => {
      try {
        setStatus((await invoke(command)) as LicenceStatus);
      } catch {
        // Rust continue d'appliquer la règle : on garde le dernier état affiché.
      }
    },
    [invoke],
  );

  useEffect(() => {
    const sync = () => void check("licence_sync");
    // Aucun minuteur (règle du front) : on relit au retour sur la fenêtre et après chaque écriture.
    const local = () => void check("licence_status");
    window.addEventListener("focus", local);
    window.addEventListener(LICENCE_CHANGED, local);
    window.addEventListener("online", sync);
    i18n.on("languageChanged", setLanguage);
    sync();
    return () => {
      window.removeEventListener("focus", local);
      window.removeEventListener(LICENCE_CHANGED, local);
      window.removeEventListener("online", sync);
      i18n.off("languageChanged", setLanguage);
    };
  }, [check, i18n]);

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
      <Button variant="contour" disabled={busy} onClick={() => void run(() => check("licence_sync"))}>
        {i18n.t("desktop.check")}
      </Button>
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
