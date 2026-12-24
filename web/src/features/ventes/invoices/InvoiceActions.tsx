import { useState, useSyncExternalStore } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { translateError } from "@/i18n/apiErrors";

import type { Invoice } from "../api";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { useVentesAccess } from "../hooks/useVentesAccess";

import { useInvoicePdf } from "./useInvoicePdf";
import { useInvoiceWrites } from "./useInvoiceWrites";

export interface InvoiceActionsProps {
  readonly invoice: Invoice;
  readonly etag: string | null;
  readonly onIssued: () => void;
  readonly onDeleted: () => void;
}

const PDF_REASON_ID = "invoice-pdf-reason";
const WRITE_REASON_ID = "invoice-write-reason";

/** PDF, Émettre, Supprimer le brouillon. Le confort d'affichage seulement : le serveur décide (R4). */
export function InvoiceActions({ invoice, etag, onIssued, onDeleted }: InvoiceActionsProps) {
  const { t } = useTranslation();
  const api = useApi();
  const access = useVentesAccess();
  const online = useSyncExternalStore(api.connection.subscribe, api.connection.get, () => true);
  const [asking, setAsking] = useState<"issue" | "delete" | null>(null);
  const pdf = useInvoicePdf(invoice.id);
  const writes = useInvoiceWrites(invoice.id, etag, { onIssued, onDeleted });

  const draft = invoice.status === "DRAFT";
  const blocked = access.readOnly || !online || writes.busy;
  const failure = writes.problem ?? pdf.failure;
  const described = access.readOnly ? WRITE_REASON_ID : undefined;
  const pdfName =
    invoice.invoice_type === "avoir"
      ? t("ventes.invoices.detail.creditNoteFile", { number: invoice.number ?? "" })
      : t("ventes.invoices.detail.invoiceFile", { number: invoice.number ?? "" });

  const confirm = async () => {
    await (asking === "issue" ? writes.issue() : writes.remove());
    setAsking(null);
  };

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap gap-2">
        {access.can("ventes.view") && (
          <Button
            variant="contour"
            disabled={draft || pdf.busy}
            aria-busy={pdf.busy}
            aria-describedby={draft ? PDF_REASON_ID : undefined}
            onClick={() => {
              void pdf.download(pdfName);
            }}
          >
            {t("ventes.invoices.detail.pdf")}
          </Button>
        )}
        {draft && access.can("ventes.confirm") && (
          <Button
            disabled={blocked}
            aria-describedby={described}
            onClick={() => {
              setAsking("issue");
            }}
          >
            {t("ventes.invoices.detail.issue")}
          </Button>
        )}
        {draft && access.can("ventes.create") && (
          <Button
            variant="contour"
            disabled={blocked || !writes.canRemove}
            aria-describedby={described}
            onClick={() => {
              setAsking("delete");
            }}
          >
            {t("ventes.invoices.detail.delete")}
          </Button>
        )}
      </div>
      {draft && (
        <p id={PDF_REASON_ID} className="text-t-legende text-texte-secondaire">
          {t("ventes.invoices.detail.pdfDraft")}
        </p>
      )}
      {draft && access.readOnly && (
        <p id={WRITE_REASON_ID} className="text-t-legende text-texte-secondaire">
          {t("ventes.readOnly.reason")}
        </p>
      )}
      {failure !== null && (
        <p role="alert" className="text-t-corps text-titre">
          {translateError(failure, t).message}
        </p>
      )}
      <ConfirmDialog
        open={asking !== null}
        title={asking === "delete" ? t("ventes.invoices.detail.delete") : t("ventes.invoices.detail.issue")}
        description={asking === "delete" ? t("ventes.invoices.detail.confirmDelete") : t("ventes.invoices.detail.confirmIssue")}
        confirmLabel={t("ventes.confirm.confirm")}
        busy={writes.busy}
        onConfirm={() => {
          void confirm();
        }}
        onCancel={() => {
          setAsking(null);
        }}
      />
    </div>
  );
}
