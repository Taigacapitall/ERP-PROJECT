import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";


import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { amountCell, cell, useMoney } from "@/features/accounting/hooks";
import { ErrorNote, Table } from "@/features/accounting/shared";
import { SelectField, TextField } from "@/features/ventes/components/fields";
import { CURRENCIES } from "@/features/ventes/invoices/columns";
import { useIntent } from "@/features/ventes/hooks/useIntent";

import { createOrder, listOrders, listSuppliers, orderAction, receiveGoods, type PurchaseOrder } from "./api";
import { useCatalog } from "./catalog";
import { vatFor, type DraftLine } from "./draft";
import { OrderLineFields } from "./OrderLineFields";
import { receiptIssues } from "./issues";
import { ReceiptIssues } from "./ReceiptIssues";
import { decimal, today, usePages, usePurchasing, useWrite } from "./hooks";
import { More } from "./shared";

const EMPTY: DraftLine = { item_code: "", designation: "", quantity: "", unit_price_ht: "", vat: "", service: false };

export function OrdersScreen() {
  const { t } = useTranslation();
  const api = useApi();
  const money = useMoney();
  const access = usePurchasing();
  const intent = useIntent();
  const orders = usePages("orders", listOrders);
  const suppliers = usePages("suppliers", listSuppliers);
  const [supplierId, setSupplierId] = useState("");
  const [chosenCurrency, setChosenCurrency] = useState<"" | (typeof CURRENCIES)[number]>("");
  const catalog = useCatalog();
  const [lines, setLines] = useState([EMPTY]);
  const [receiving, setReceiving] = useState<PurchaseOrder | null>(null);
  const preferred = suppliers.rows.find((row) => row.id === supplierId)?.preferred_currency;
  const currency = chosenCurrency !== "" ? chosenCurrency : CURRENCIES.find((code) => code === preferred) ?? CURRENCIES[0];
  const create = useWrite(
    async () => {
      const payload = {
        supplier_id: supplierId,
        order_date: today(),
        currency,
        lines: lines.map(({ vat, service, ...line }) => ({
          ...line,
          quantity: decimal(line.quantity),
          unit_price_ht: decimal(line.unit_price_ht),
          vat_code: vatFor(catalog.data, supplierId, line.item_code, vat),
          stocked: !service,
        })),
      };
      const { id, idempotencyKey } = intent.forPayload(payload);
      await createOrder(api, { id, ...payload }, idempotencyKey);
    },
    () => {
      intent.done();
      setLines([EMPTY]);
    },
  );
  const act = useWrite((value: { id: string; action: "confirm" | "cancel" }) => orderAction(api, value.id, value.action));
  const names = new Map(suppliers.rows.map((row) => [row.id, row.name]));

  function submit(event: SubmitEvent) {
    event.preventDefault();
    create.mutate(undefined);
  }

  const change = (index: number, patch: Partial<DraftLine>) => {
    setLines(lines.map((line, i) => (i === index ? { ...line, ...patch } : line)));
  };

  return (
    <div className="flex flex-col gap-4">
      <ErrorNote error={orders.error ?? suppliers.error ?? catalog.error ?? create.error ?? act.error} />
      {access.canCreate && (
        <form onSubmit={submit} className="flex flex-col items-start gap-3">
          <SelectField label={t("achats.supplier")} value={supplierId} required onChange={(e) => { setSupplierId(e.target.value); }}>
            <option value="">{t("achats.choose")}</option>
            {suppliers.rows.filter((row) => row.is_active).map((row) => (
              <option key={row.id} value={row.id}>{row.name}</option>
            ))}
          </SelectField>
          <More list={suppliers} />
          <SelectField
            label={t("achats.currency")}
            value={currency}
            onChange={(e) => {
              setChosenCurrency(CURRENCIES.find((code) => code === e.target.value) ?? "");
              // Un article est valorisé dans une devise : le choix du catalogue est à refaire.
              if (catalog.data?.stock_enabled === true) setLines(lines.map((line) => (line.service ? line : { ...line, item_code: "" })));
            }}
          >
            {CURRENCIES.map((code) => (
              <option key={code} value={code}>{code}</option>
            ))}
          </SelectField>
          {lines.map((line, index) => (
            <OrderLineFields
              key={index}
              number={index + 1}
              line={line}
              currency={currency}
              supplierId={supplierId}
              catalog={catalog.data}
              change={(patch) => { change(index, patch); }}
            />
          ))}
          <p className="text-t-legende text-legende">{t("achats.vatToValidate")}</p>
          <div className="flex flex-wrap gap-2">
            <Button variant="contour" onClick={() => { setLines([...lines, EMPTY]); }}>{t("achats.addLine")}</Button>
            <Button type="submit" disabled={create.isPending || catalog.data === undefined}>{t("achats.addOrder")}</Button>
          </div>
        </form>
      )}
      {orders.isPending && <p role="status">{t("achats.loading")}</p>}
      {orders.data !== undefined && orders.rows.length === 0 && <p>{t("achats.empty")}</p>}
      {orders.rows.length > 0 && (
        <Table label={t("achats.orders.title")} headers={[t("achats.number"), t("achats.supplier"), t("achats.date"), t("achats.total"), t("achats.status"), t("achats.action")]}>
          {orders.rows.map((order) => {
            const ref = order.number ?? order.id.slice(0, 8);
            const open = order.status === "CONFIRMED" || order.status === "PARTIALLY_RECEIVED";
            return (
              <tr key={order.id}>
                <td className={cell}>{ref}</td>
                <td className={cell}>{names.get(order.supplier_id) ?? order.supplier_id.slice(0, 8)}</td>
                <td className={cell}>{order.order_date}</td>
                <td className={amountCell}>{money(order.total_ttc, order.currency)}</td>
                <td className={cell}>{t(`achats.statuses.${order.status}`)}</td>
                <td className={cell}>
                  <div className="flex flex-wrap gap-2">
                    {access.canApprove && order.status === "DRAFT" && (
                      <Button variant="contour" disabled={act.isPending} onClick={() => { act.mutate({ id: order.id, action: "confirm" }); }}>
                        {t("achats.confirm", { number: ref })}
                      </Button>
                    )}
                    {access.canApprove && (order.status === "DRAFT" || order.status === "CONFIRMED") && (
                      <Button variant="contour" disabled={act.isPending} onClick={() => { act.mutate({ id: order.id, action: "cancel" }); }}>
                        {t("achats.cancel", { number: ref })}
                      </Button>
                    )}
                    {access.canReceive && open && (
                      <Button variant="contour" onClick={() => { setReceiving(order); }}>{t("achats.receive", { number: ref })}</Button>
                    )}
                  </div>
                </td>
              </tr>
            );
          })}
        </Table>
      )}
      <More list={orders} />
      {receiving !== null && <ReceiptForm key={receiving.id} order={receiving} close={() => { setReceiving(null); }} />}
    </div>
  );
}

function ReceiptForm({ order, close }: { readonly order: PurchaseOrder; readonly close: () => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const intent = useIntent();
  const [quantities, setQuantities] = useState<Record<string, string>>({});
  const catalog = useCatalog();
  const issues = receiptIssues(order, catalog.data);
  const blocked = issues.some((issue) => issue.lineIds.some((id) => (quantities[id] ?? "").trim() !== ""));
  const save = useWrite(
    async () => {
      const lines = Object.entries(quantities)
        .filter(([, value]) => value.trim() !== "")
        .map(([order_line_id, value]) => ({ order_line_id, quantity: decimal(value) }));
      const payload = { receipt_date: today(), lines };
      const { id, idempotencyKey } = intent.forPayload(payload);
      await receiveGoods(api, order.id, { id, ...payload }, idempotencyKey);
    },
    () => {
      intent.done();
      close();
    },
  );

  function submit(event: SubmitEvent) {
    event.preventDefault();
    save.mutate(undefined);
  }

  return (
    <form onSubmit={submit} aria-label={t("achats.receipt")} className="flex flex-col items-start gap-3">
      <h2 className="font-titre text-t-h2 text-titre">{t("achats.receipt")}</h2>
      <ErrorNote error={save.error} />
      <ReceiptIssues order={order} issues={issues} />
      {order.lines.map((line) => (
        <TextField
          key={line.line_id}
          autoFocus={line === order.lines[0]}
          inputMode="decimal"
          label={t("achats.receivedQuantity", { item: line.designation, received: line.quantity_received, ordered: line.quantity_ordered })}
          value={quantities[line.line_id] ?? ""}
          onChange={(e) => { setQuantities({ ...quantities, [line.line_id]: e.target.value }); }}
        />
      ))}
      <div className="flex gap-2">
        <Button type="submit" disabled={save.isPending || blocked}>{t("achats.saveReceipt")}</Button>
        <Button variant="contour" onClick={close}>{t("achats.close")}</Button>
      </div>
    </form>
  );
}
