import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { amountCell, cell, useMoney } from "@/features/accounting/hooks";
import { ErrorNote, Table } from "@/features/accounting/shared";
import { decimal, today } from "@/features/achats/hooks";
import { SelectField, TextField } from "@/features/ventes/components/fields";
import { useIntent } from "@/features/ventes/hooks/useIntent";

import { ACCEPT } from "./categories";
import { listAccounts, listPayables, paySupplier, type Account, type Payable } from "./api";
import { readAttachment, useTreasury, useTreasuryQuery, useTreasuryWrite } from "./hooks";

export function PayScreen() {
  const { t } = useTranslation();
  const money = useMoney();
  const access = useTreasury();
  const payables = useTreasuryQuery(["payables"], listPayables, access.canReport);
  const accounts = useTreasuryQuery(["accounts"], listAccounts);
  const [chosen, setChosen] = useState("");
  const invoice = payables.data?.find((row) => row.invoice_id === chosen);
  if (!access.canReport) return <p>{t("tresorerie.noRight")}</p>;
  return (
    <div className="flex flex-col gap-4">
      <ErrorNote error={payables.error ?? accounts.error} />
      {payables.isPending && <p role="status">{t("tresorerie.loading")}</p>}
      {payables.data?.length === 0 && <p>{t("tresorerie.nothingToPay")}</p>}
      {payables.data !== undefined && payables.data.length > 0 && (
        <Table label={t("tresorerie.suppliers.title")} headers={[t("tresorerie.payee"), t("tresorerie.reference"), t("tresorerie.dueDate"), t("tresorerie.total"), t("tresorerie.paid"), t("tresorerie.remaining"), t("tresorerie.action")]}>
          {payables.data.map((row) => (
            <tr key={row.invoice_id}>
              <td className={cell}>{row.supplier_name}</td>
              <td className={cell}>{row.reference}</td>
              <td className={cell}>{row.due_date}</td>
              <td className={amountCell}>{money(row.total_ttc, row.currency)}</td>
              <td className={amountCell}>{money(row.paid, row.currency)}</td>
              <td className={amountCell}>{money(row.remaining, row.currency)}</td>
              <td className={cell}>
                {access.canRecord && (
                  <Button variant="contour" onClick={() => { setChosen(row.invoice_id); }}>{t("tresorerie.pay", { reference: row.reference })}</Button>
                )}
              </td>
            </tr>
          ))}
        </Table>
      )}
      {invoice !== undefined && <PayForm key={invoice.invoice_id} invoice={invoice} accounts={accounts.data ?? []} />}
    </div>
  );
}

function PayForm({ invoice, accounts }: { readonly invoice: Payable; readonly accounts: readonly Account[] }) {
  const { t } = useTranslation();
  const api = useApi();
  const intent = useIntent();
  const [account, setAccount] = useState("");
  const [amount, setAmount] = useState("");
  const [settled, setSettled] = useState("");
  const [date, setDate] = useState(today);
  const [reason, setReason] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const source = accounts.find((a) => a.id === account);
  const exchange = source !== undefined && source.currency !== invoice.currency;
  const pay = useTreasuryWrite(
    async () => {
      const payload = {
        invoice_id: invoice.invoice_id,
        account_id: account,
        amount: decimal(amount),
        settled_amount: exchange ? decimal(settled) : null,
        movement_date: date,
        reason,
        attachment: await readAttachment(file),
      };
      const { id, idempotencyKey } = intent.forPayload(payload);
      await paySupplier(api, { id, ...payload }, idempotencyKey);
    },
    () => { intent.done(); setAmount(""); setSettled(""); setReason(""); setFile(null); },
  );
  function submit(event: SubmitEvent) {
    event.preventDefault();
    pay.mutate(undefined);
  }
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-4">
      <h2 className="w-full font-semibold text-titre">{t("tresorerie.pay", { reference: invoice.reference })}</h2>
      <SelectField label={t("tresorerie.account")} value={account} required onChange={(e) => { setAccount(e.target.value); }}>
        <option value="">{t("tresorerie.chooseAccount")}</option>
        {accounts.filter((a) => a.active).map((a) => <option key={a.id} value={a.id}>{`${a.name} (${a.currency})`}</option>)}
      </SelectField>
      <TextField label={t("tresorerie.amount")} inputMode="decimal" value={amount} required onChange={(e) => { setAmount(e.target.value); }} />
      {exchange && (
        <TextField label={t("tresorerie.settled", { currency: invoice.currency })} inputMode="decimal" value={settled} required onChange={(e) => { setSettled(e.target.value); }} />
      )}
      <TextField label={t("tresorerie.date")} type="date" value={date} required onChange={(e) => { setDate(e.target.value); }} />
      <TextField label={t("tresorerie.reason")} value={reason} required onChange={(e) => { setReason(e.target.value); }} />
      <TextField label={t("tresorerie.attachment")} type="file" accept={ACCEPT} onChange={(e) => { setFile(e.target.files?.[0] ?? null); }} />
      <Button type="submit" disabled={pay.isPending}>{t("tresorerie.confirmPay")}</Button>
      {pay.isSuccess && <p role="status">{t("tresorerie.saved")}</p>}
      <ErrorNote error={pay.error} />
    </form>
  );
}
