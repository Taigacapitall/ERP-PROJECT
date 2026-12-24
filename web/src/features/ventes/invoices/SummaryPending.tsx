import { useTranslation } from "react-i18next";

import type { SummaryStatus } from "./useSummaryState";

/** Valeur pas encore reçue (ou indisponible) : dit en toutes lettres, jamais inventé. */
export function SummaryPending({ status }: { readonly status: Exclude<SummaryStatus, "ready"> }) {
  const { t } = useTranslation();
  const busy = status === "pending";
  return (
    <span aria-busy={busy}>
      <span aria-hidden="true">{busy ? t("ventes.invoices.summary.pendingMark") : t("ventes.invoices.summary.missingMark")}</span>
      <span className="sr-only">{busy ? t("ventes.invoices.summary.pending") : t("ventes.invoices.summary.missing")}</span>
    </span>
  );
}
