import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { formatDate, formatMoney } from "@/lib/format";

import { customerStatement, type CustomerListItem } from "../api";
import { FormDialog } from "../components/FormDialog";
import { ListError, ListLoading } from "../components/ListStates";
import { StatusPill } from "../components/StatusPill";
import { useInvoiceSummaries } from "../hooks/useInvoiceSummaries";
import { useVentesAccess } from "../hooks/useVentesAccess";
import { ventesKey } from "../keys";

const TOTALS = ["invoiced", "credited", "paid", "balance"] as const;

/** Fiche et relevé. Aucun calcul : les totaux sont ceux du serveur, par devise. */
export function CustomerSheet({ customer, onClose }: { readonly customer: CustomerListItem; readonly onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { entrepriseId } = useVentesAccess();
  const id = customer.partner.id;
  const statement = useQuery({
    queryKey: ventesKey(entrepriseId, "statement", id),
    queryFn: ({ signal }) => customerStatement(api, id, signal),
  });
  const summaries = useInvoiceSummaries((statement.data?.invoices ?? []).map((view) => view.invoice.id));
  const money = (value: { readonly amount: string; readonly currency: string }) => formatMoney(value.amount, value.currency, i18n.language);
  const identity = [
    [t("ventes.customers.columns.nif"), customer.partner.nif],
    [t("ventes.customers.columns.rccm"), customer.partner.rccm],
    [t("ventes.customers.columns.address"), customer.partner.address],
    [t("ventes.customers.columns.currency"), customer.preferred_currency],
    [
      t("ventes.customers.columns.terms"),
      t("ventes.customers.terms", { label: customer.payment_terms.label, days: customer.payment_terms.days }),
    ],
  ] as const;

  return (
    <FormDialog title={customer.partner.name} description={t("ventes.customers.sheet.description")} onClose={onClose} side>
      <dl className="grid grid-cols-2 gap-2 text-t-corps">
        {identity.map(([term, value]) => (
          <div key={term}>
            <dt className="text-t-legende text-texte-secondaire">{term}</dt>
            <dd>{value ?? t("ventes.customers.sheet.none")}</dd>
          </div>
        ))}
      </dl>
      <h3 className="font-titre text-t-corps font-semibold text-titre">{t("ventes.customers.sheet.contacts")}</h3>
      {customer.contacts.length === 0 ? (
        <p className="text-t-corps text-texte-secondaire">{t("ventes.customers.sheet.noContacts")}</p>
      ) : (
        <ul className="text-t-corps">
          {customer.contacts.map((contact, index) => (
            <li key={index}>
              {[contact.name, contact.role, contact.email, contact.phone].filter((part) => part !== null).join(" · ")}
            </li>
          ))}
        </ul>
      )}
      {statement.isPending && <ListLoading />}
      {statement.isError && (
        <ListError
          error={statement.error}
          onRetry={() => {
            void statement.refetch();
          }}
        />
      )}
      {statement.data !== undefined && (
        <>
          <h3 className="font-titre text-t-corps font-semibold text-titre">{t("ventes.customers.sheet.totals")}</h3>
          {Object.entries(statement.data.totals).map(([currency, totals]) => (
            <dl key={currency} aria-label={currency} className="grid grid-cols-4 gap-2 text-t-corps">
              {TOTALS.map((name) => (
                <div key={name}>
                  <dt className="text-t-legende text-texte-secondaire">{t(`ventes.customers.sheet.${name}`)}</dt>
                  <dd className="tabular-nums">{money(totals[name])}</dd>
                </div>
              ))}
            </dl>
          ))}
          <h3 className="font-titre text-t-corps font-semibold text-titre">{t("ventes.customers.sheet.invoices")}</h3>
          {statement.data.invoices.length === 0 && <p className="text-t-corps text-texte-secondaire">{t("ventes.customers.sheet.noInvoices")}</p>}
          <ul className="flex flex-col gap-1 text-t-corps">
            {statement.data.invoices.map((view) => {
              const summary = summaries.get(view.invoice.id);
              return (
                <li key={view.invoice.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-filet py-1">
                  <span>{view.invoice.number ?? t("ventes.customers.sheet.noNumber")}</span>
                  <span>{formatDate(view.invoice.invoice_date, i18n.language)}</span>
                  <span className="tabular-nums">{money(view.net_due)}</span>
                  {summary !== undefined && <StatusPill state={summary.display_state} />}
                </li>
              );
            })}
          </ul>
          <h3 className="font-titre text-t-corps font-semibold text-titre">{t("ventes.customers.sheet.payments")}</h3>
          {statement.data.payments.length === 0 && <p className="text-t-corps text-texte-secondaire">{t("ventes.customers.sheet.noPayments")}</p>}
          <ul className="flex flex-col gap-1 text-t-corps">
            {statement.data.payments.map((payment) => (
              <li key={payment.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-filet py-1">
                <span>{formatDate(payment.payment_date, i18n.language)}</span>
                <span>{t(`ventes.payments.method.${payment.method}`)}</span>
                <span className="tabular-nums">{money(payment.amount)}</span>
                <span>{t(`ventes.payments.status.${payment.status}`)}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      <div className="flex justify-end">
        <Button variant="contour" onClick={onClose}>
          {t("ventes.customers.sheet.close")}
        </Button>
      </div>
    </FormDialog>
  );
}
