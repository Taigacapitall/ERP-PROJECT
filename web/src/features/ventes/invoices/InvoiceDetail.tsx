import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { formatDate, formatDateTime } from "@/lib/format";

import { getInvoice } from "../api";
import { FormDialog } from "../components/FormDialog";
import { ListError, ListLoading } from "../components/ListStates";
import { StatusPill } from "../components/StatusPill";
import { useVentesAccess } from "../hooks/useVentesAccess";

import { InvoiceActions } from "./InvoiceActions";
import { InvoiceLines } from "./InvoiceLines";
import { InvoiceTotals } from "./InvoiceTotals";
import { invoiceDetailKey } from "./refresh";
import { SummaryPending } from "./SummaryPending";
import { useSummaryState } from "./useSummaryState";

export interface InvoiceDetailProps {
  readonly invoiceId: string;
  readonly onClose: () => void;
  /** La facture a changé (émise) : la liste appelante se relit. */
  readonly onChanged: () => void;
  /** Le brouillon est supprimé : l'appelant ferme le détail. */
  readonly onDeleted: () => void;
}

/** Panneau latéral d'une facture (même choix que la fiche client, E4b A-01). */
export function InvoiceDetail({ invoiceId, onClose, onChanged, onDeleted }: InvoiceDetailProps) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { entrepriseId } = useVentesAccess();
  const [issued, setIssued] = useState(false);
  const detail = useQuery({
    queryKey: invoiceDetailKey(entrepriseId, invoiceId),
    queryFn: ({ signal }) => getInvoice(api, invoiceId, signal),
  });
  // `display_state` n'est pas dans le détail : une seule source de vérité, les résumés (C-2).
  const summaries = useSummaryState([invoiceId]);
  const view = detail.data?.data;
  const summary = summaries.get(invoiceId);
  const status = summaries.status(invoiceId);
  const title = view === undefined ? t("ventes.invoices.detail.title") : (view.invoice.number ?? t("ventes.state.draft"));

  return (
    <FormDialog title={title} description={t("ventes.invoices.detail.description")} onClose={onClose} side>
      {detail.isPending && <ListLoading />}
      {detail.isError && (
        <ListError
          error={detail.error}
          onRetry={() => {
            void detail.refetch();
          }}
        />
      )}
      {view !== undefined && (
        <>
          <div className="flex flex-wrap items-center gap-3 text-t-corps">
            {summary !== undefined ? <StatusPill state={summary.display_state} /> : status !== "ready" && <SummaryPending status={status} />}
            <span className="font-semibold text-titre">{view.customer_name}</span>
            <span>{t("ventes.invoices.detail.dated", { date: formatDate(view.invoice.invoice_date, i18n.language) })}</span>
            <span>{t("ventes.invoices.detail.due", { date: formatDate(view.invoice.due_date, i18n.language) })}</span>
            <span>{view.invoice.currency}</span>
          </div>
          <p role="status" aria-live="polite" className="text-t-corps text-titre">
            {issued ? t("ventes.invoices.detail.issued") : null}
          </p>
          <InvoiceActions
            invoice={view.invoice}
            etag={detail.data?.etag ?? null}
            onIssued={() => {
              setIssued(true);
              onChanged();
            }}
            onDeleted={onDeleted}
          />
          <InvoiceLines lines={view.invoice.lines} />
          <InvoiceTotals view={view} />
          {view.invoice.rejection_reason !== null && (
            <p className="text-t-corps text-titre">
              {t("ventes.invoices.detail.rejection", { reason: view.invoice.rejection_reason })}
            </p>
          )}
          {view.invoice.fiscal_stamp !== null && (
            <section className="flex flex-col gap-1 text-t-legende">
              <h3 className="font-semibold text-titre">{t("ventes.invoices.detail.stamp")}</h3>
              <p>{t("ventes.invoices.detail.stampDevice", { value: view.invoice.fiscal_stamp.device_id })}</p>
              <p className="break-all">{t("ventes.invoices.detail.stampCode", { value: view.invoice.fiscal_stamp.auth_code })}</p>
              <p>
                {t("ventes.invoices.detail.stampDate", {
                  value: formatDateTime(view.invoice.fiscal_stamp.certified_at, i18n.language),
                })}
              </p>
            </section>
          )}
        </>
      )}
      <div className="flex justify-end">
        <Button variant="contour" onClick={onClose}>
          {t("ventes.invoices.detail.close")}
        </Button>
      </div>
    </FormDialog>
  );
}
