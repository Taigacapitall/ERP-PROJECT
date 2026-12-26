import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";
import { translateError } from "@/i18n/apiErrors";
import { formatDate } from "@/lib/format";
import { QueueFailure } from "@/offline/queue/QueueNotice";

import { ConfirmDialog } from "../../components/ConfirmDialog";
import { CustomerCombobox } from "../../components/CustomerCombobox";
import { SelectField, TextField } from "../../components/fields";
import { FormDialog } from "../../components/FormDialog";
import { ventesErrorKey } from "../../errors";

import type { IssueCode } from "./draft";
import { LinesEditor } from "./LinesEditor";
import { useInvoiceDraft } from "./useInvoiceDraft";

const CURRENCIES = ["USD", "CDF"] as const;

export interface InvoiceFormDialogProps {
  readonly onClose: () => void;
  readonly onCreated: (invoiceId: string) => void;
}

/** Nouveau brouillon de facture. Aucun total ici : le serveur les calcule (R4). */
export function InvoiceFormDialog({ onClose, onCreated }: InvoiceFormDialogProps) {
  const { t, i18n } = useTranslation();
  const draft = useInvoiceDraft(onCreated, onClose);
  const form = useRef<HTMLFormElement>(null);
  const [leaving, setLeaving] = useState(false);
  const { refusals, problem } = draft;

  useEffect(() => {
    if (refusals > 0) form.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
  }, [refusals]);

  const message = (code: IssueCode | undefined) =>
    code === undefined ? null : t(`ventes.invoiceForm.issue.${code}`);
  const close = () => {
    if (draft.dirty) setLeaving(true);
    else onClose();
  };
  const specific = ventesErrorKey(problem);
  const failure = problem === null ? null : translateError(problem, t);

  return (
    <FormDialog
      title={t("ventes.invoiceForm.title")}
      description={t("ventes.invoiceForm.description")}
      onClose={close}
      busy={draft.busy}
      wide
    >
      <form
        ref={form}
        noValidate
        className="flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          void draft.submit();
        }}
      >
        <CustomerCombobox
          label={t("ventes.invoiceForm.customer")}
          value={draft.customer}
          error={message(draft.issues.header.customer)}
          onChange={draft.setCustomer}
        />
        <div className="grid grid-cols-3 gap-3 max-md:grid-cols-1">
          <SelectField
            label={t("ventes.invoiceForm.currency")}
            value={draft.currency ?? ""}
            error={message(draft.issues.header.currency)}
            onChange={(event) => {
              draft.setCurrency(CURRENCIES.find((code) => code === event.target.value) ?? null);
            }}
          >
            {draft.currency === null && <option value="">{t("ventes.invoiceForm.customerCurrency")}</option>}
            {CURRENCIES.map((code) => (
              <option key={code} value={code}>
                {t(`ventes.customers.currency.${code}`)}
              </option>
            ))}
          </SelectField>
          <TextField
            label={t("ventes.invoiceForm.invoiceDate")}
            type="date"
            value={draft.invoiceDate}
            error={message(draft.issues.header.invoiceDate)}
            onChange={(event) => {
              draft.setInvoiceDate(event.target.value);
            }}
          />
          <TextField
            label={t("ventes.invoiceForm.dueDate")}
            type="date"
            value={draft.dueDate}
            error={message(draft.issues.header.dueDate)}
            onChange={(event) => {
              draft.setDueDate(event.target.value);
            }}
          />
        </div>
        {draft.suggestion !== null && draft.suggestion !== draft.dueDate && (
          <div>
            <Button
              variant="contour"
              onClick={() => {
                draft.setDueDate(draft.suggestion ?? "");
              }}
            >
              {t("ventes.invoiceForm.useSuggestion", { date: formatDate(draft.suggestion, i18n.language) })}
            </Button>
          </div>
        )}
        <LinesEditor draft={draft} />
        <p className="text-t-legende text-texte-secondaire">{t("ventes.invoiceForm.totalsLater")}</p>
        {failure !== null && (
          <div role="alert" className="text-t-corps text-titre">
            <p>{specific === null ? failure.message : t(specific.key)}</p>
            {failure.reference !== null && <p className="text-t-legende">{failure.reference}</p>}
          </div>
        )}
        {draft.queueing && <p className="text-t-legende text-texte-secondaire">{t("queue.offlineHint")}</p>}
        <QueueFailure result={draft.local} />
        <div className="flex justify-end gap-2">
          {draft.canDefer && (
            <Button type="submit" variant="contour" disabled={draft.busy} onClick={draft.defer}>
              {t("queue.submit")}
            </Button>
          )}
          <Button variant="contour" onClick={close} disabled={draft.busy}>
            {t("ventes.confirm.cancel")}
          </Button>
          <Button type="submit" disabled={draft.busy} aria-busy={draft.busy}>
            {draft.queueing ? t("queue.submit") : t("ventes.invoiceForm.submit")}
          </Button>
        </div>
      </form>
      <ConfirmDialog
        open={leaving}
        title={t("ventes.invoiceForm.leave.title")}
        description={t("ventes.invoiceForm.leave.body")}
        confirmLabel={t("ventes.invoiceForm.leave.confirm")}
        onConfirm={onClose}
        onCancel={() => {
          setLeaving(false);
        }}
      />
    </FormDialog>
  );
}
