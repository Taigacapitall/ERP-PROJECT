import type { AddResult } from "@vorpal/offline-core";
import { useTranslation } from "react-i18next";

/** Échec d'enregistrement local : le dire sans ambiguïté, la saisie reste à l'écran. */
export function QueueFailure({ result }: { readonly result: AddResult | null }) {
  const { t } = useTranslation();
  if (result === null || result === "added") return null;
  return (
    <p role="alert" className="text-t-corps font-semibold text-titre">
      {t("queue.notSaved")}
    </p>
  );
}
