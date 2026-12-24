import { useTranslation } from "react-i18next";

import { formatMoney } from "@/lib/format";

import type { InvoiceView } from "../api";

/** Totaux du serveur, sans aucun calcul. `null` (donnée ancienne) : la ligne est marquée indisponible. */
export function InvoiceTotals({ view }: { readonly view: InvoiceView }) {
  const { t, i18n } = useTranslation();
  const { invoice } = view;
  const entries = [
    ["totalHt", invoice.total_ht],
    ["totalVat", invoice.total_vat],
    ["totalTtc", invoice.total_ttc],
    ["credited", view.credited],
    ["paid", view.paid],
    ["netDue", view.net_due],
  ] as const;
  return (
    <dl className="ml-auto grid w-full max-w-xs grid-cols-2 gap-x-4 gap-y-1 text-t-corps">
      {entries.map(([name, money]) => (
        <div key={name} className="contents">
          <dt className="text-texte-secondaire">{t(`ventes.invoices.detail.${name}`)}</dt>
          <dd className="text-right tabular-nums">
            {money === null ? t("ventes.invoices.detail.none") : formatMoney(money.amount, money.currency, i18n.language)}
          </dd>
        </div>
      ))}
      <dt className="text-texte-secondaire">{t("ventes.invoices.detail.daysOverdue")}</dt>
      <dd className="text-right tabular-nums">{view.days_overdue}</dd>
    </dl>
  );
}
