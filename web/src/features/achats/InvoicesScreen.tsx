import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { amountCell, cell, useMoney } from "@/features/accounting/hooks";
import { ErrorNote, Table } from "@/features/accounting/shared";
import { SelectField, TextField } from "@/features/ventes/components/fields";
import { useIntent } from "@/features/ventes/hooks/useIntent";

import { cancelSupplierInvoice, listOrders, listSupplierInvoices, recordInvoice } from "./api";
import { decimal, today, usePages, usePurchasing, useWrite } from "./hooks";
import { More } from "./shared";

export function SupplierInvoicesScreen() {
  const { t } = useTranslation();
  const api = useApi();
  const money = useMoney();
  const access = usePurchasing();
  const intent = useIntent();
  const invoices = usePages("invoices", listSupplierInvoices);
  const orders = usePages("orders", listOrders);
  const [orderId, setOrderId] = useState("");
  const [reference, setReference] = useState("");
  const [quantities, setQuantities] = useState<Record<string, string>>({});
  const order = orders.rows.find((row) => row.id === orderId);
  const create = useWrite(
    async () => {
      const lines = Object.entries(quantities)
        .filter(([, value]) => value.trim() !== "")
        .map(([order_line_id, value]) => ({ order_line_id, quantity: decimal(value) }));
      const payload = { purchase_order_id: orderId, reference, invoice_date: today(), lines };
      const { id, idempotencyKey } = intent.forPayload(payload);
      await recordInvoice(api, { id, ...payload }, idempotencyKey);
    },
    () => {
      intent.done();
      setReference("");
      setQuantities({});
    },
  );
  const cancel = useWrite((id: string) => cancelSupplierInvoice(api, id));

  function submit(event: SubmitEvent) {
    event.preventDefault();
    create.mutate(undefined);
  }

  return (
    <div className="flex flex-col gap-4">
      <ErrorNote error={invoices.error ?? orders.error ?? create.error ?? cancel.error} />
      {access.canCreate && (
        <form onSubmit={submit} className="flex flex-col items-start gap-3">
          <SelectField label={t("achats.order")} value={orderId} required onChange={(e) => { setOrderId(e.target.value); setQuantities({}); }}>
            <option value="">{t("achats.choose")}</option>
            {orders.rows.filter((row) => row.status === "PARTIALLY_RECEIVED" || row.status === "RECEIVED").map((row) => (
              <option key={row.id} value={row.id}>{row.number}</option>
            ))}
          </SelectField>
          <More list={orders} />
          <TextField label={t("achats.reference")} value={reference} required onChange={(e) => { setReference(e.target.value); }} />
          {order?.lines.map((line) => (
            <TextField
              key={line.line_id}
              inputMode="decimal"
              label={t("achats.invoicedQuantity", { item: line.designation, received: line.quantity_received })}
              value={quantities[line.line_id] ?? ""}
              onChange={(e) => { setQuantities({ ...quantities, [line.line_id]: e.target.value }); }}
            />
          ))}
          <Button type="submit" disabled={create.isPending}>{t("achats.addInvoice")}</Button>
        </form>
      )}
      {invoices.isPending && <p role="status">{t("achats.loading")}</p>}
      {invoices.data !== undefined && invoices.rows.length === 0 && <p>{t("achats.empty")}</p>}
      {invoices.rows.length > 0 && (
        <Table label={t("achats.invoices.title")} headers={[t("achats.reference"), t("achats.date"), t("achats.due"), t("achats.total"), t("achats.status"), t("achats.action")]}>
          {invoices.rows.map((row) => (
            <tr key={row.id}>
              <td className={cell}>{row.reference}</td>
              <td className={cell}>{row.invoice_date}</td>
              <td className={cell}>{row.due_date}</td>
              <td className={amountCell}>{money(row.total_ttc, row.currency)}</td>
              <td className={cell}>{t(`achats.statuses.${row.status}`)}</td>
              <td className={cell}>
                {access.canApprove && row.status === "RECORDED" && (
                  <Button variant="contour" disabled={cancel.isPending} onClick={() => { cancel.mutate(row.id); }}>
                    {t("achats.cancel", { number: row.reference })}
                  </Button>
                )}
              </td>
            </tr>
          ))}
        </Table>
      )}
      <More list={invoices} />
    </div>
  );
}
