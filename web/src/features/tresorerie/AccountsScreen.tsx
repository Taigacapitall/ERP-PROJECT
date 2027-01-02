import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { amountCell, cell, useMoney } from "@/features/accounting/hooks";
import { ErrorNote, Table } from "@/features/accounting/shared";
import { SelectField, TextField } from "@/features/ventes/components/fields";
import { useIntent } from "@/features/ventes/hooks/useIntent";
import { newId } from "@/features/ventes/ids";

import { assignReceipt, createAccount, getThresholds, listAccounts, listUnassigned, saveThresholds, type Account, type Thresholds } from "./api";
import { ClosingPanel } from "./ClosingPanel";
import { useTreasury, useTreasuryQuery, useTreasuryWrite } from "./hooks";
import { MovementForm } from "./MovementForm";

const CURRENCIES = ["USD", "CDF"] as const;
const KINDS = ["cash", "bank", "mpesa", "airtel", "orange"] as const;
const THRESHOLDS = ["approval_usd", "approval_cdf", "receipt_usd", "receipt_cdf"] as const;

export function AccountsScreen() {
  const { t } = useTranslation();
  const money = useMoney();
  const access = useTreasury();
  const accounts = useTreasuryQuery(["accounts"], listAccounts);
  const rows = accounts.data ?? [];
  return (
    <div className="flex flex-col gap-6">
      <ErrorNote error={accounts.error} />
      {accounts.isPending && <p role="status">{t("tresorerie.loading")}</p>}
      {accounts.data?.length === 0 && <p>{t("tresorerie.noAccount")}</p>}
      {rows.length > 0 && access.canReport && (
        <Table label={t("tresorerie.accounts.title")} headers={[t("tresorerie.account"), t("tresorerie.kind"), t("tresorerie.balance"), t("tresorerie.pending")]}>
          {rows.map((row) => (
            <tr key={row.id}>
              <td className={cell}>{row.name}</td>
              <td className={cell}>{t(`tresorerie.kinds.${row.kind}`)}</td>
              <td className={amountCell}>{row.balance === null ? "" : money(row.balance, row.currency)}</td>
              <td className={amountCell}>{row.pending === null ? "" : money(row.pending, row.currency)}</td>
            </tr>
          ))}
        </Table>
      )}
      {access.canReport && access.canRecord && <Unassigned accounts={rows} />}
      {access.canRecord && rows.length > 0 && <MovementForm accounts={rows} />}
      {access.canCount && rows.length > 0 && <ClosingPanel accounts={rows} />}
      {access.canAdmin && <NewAccountForm />}
      {access.canAdmin && <ThresholdsForm />}
    </div>
  );
}

function Unassigned({ accounts }: { readonly accounts: readonly Account[] }) {
  const { t } = useTranslation();
  const money = useMoney();
  const api = useApi();
  const intent = useIntent();
  const list = useTreasuryQuery(["unassigned"], listUnassigned);
  const assign = useTreasuryWrite(async (value: { payment: string; account: string }) => {
    await assignReceipt(api, value.payment, value.account, intent.forPayload(value).idempotencyKey);
  }, intent.done);
  if (list.data === undefined || list.data.length === 0) return <ErrorNote error={list.error} />;
  return (
    <section className="flex flex-col gap-2">
      <h2 className="font-semibold text-titre">{t("tresorerie.unassigned")}</h2>
      <ErrorNote error={assign.error} />
      {list.data.map((receipt) => (
        <SelectField
          key={receipt.payment_id}
          label={`${receipt.customer_name} — ${money(receipt.amount, receipt.currency)} (${receipt.payment_date})`}
          value=""
          disabled={assign.isPending}
          onChange={(e) => { if (e.target.value !== "") assign.mutate({ payment: receipt.payment_id, account: e.target.value }); }}
        >
          <option value="">{t("tresorerie.chooseAccount")}</option>
          {accounts.filter((a) => a.active && a.currency === receipt.currency).map((a) => (
            <option key={a.id} value={a.id}>{a.name}</option>
          ))}
        </SelectField>
      ))}
    </section>
  );
}

function NewAccountForm() {
  const { t } = useTranslation();
  const api = useApi();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<(typeof KINDS)[number]>("cash");
  const [currency, setCurrency] = useState<"USD" | "CDF">("USD");
  const create = useTreasuryWrite(
    async () => { await createAccount(api, { id: newId(), name, kind, currency }); },
    () => { setName(""); },
  );
  function submit(event: SubmitEvent) {
    event.preventDefault();
    create.mutate(undefined);
  }
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-4">
      <TextField label={t("tresorerie.newAccount")} value={name} required onChange={(e) => { setName(e.target.value); }} />
      <SelectField label={t("tresorerie.kind")} value={kind} onChange={(e) => { setKind(e.target.value as typeof kind); }}>
        {KINDS.map((code) => <option key={code} value={code}>{t(`tresorerie.kinds.${code}`)}</option>)}
      </SelectField>
      <SelectField label={t("tresorerie.currency")} value={currency} onChange={(e) => { setCurrency(e.target.value as "USD" | "CDF"); }}>
        {CURRENCIES.map((code) => <option key={code} value={code}>{code}</option>)}
      </SelectField>
      <Button type="submit" disabled={create.isPending}>{t("tresorerie.addAccount")}</Button>
      <ErrorNote error={create.error} />
    </form>
  );
}

function ThresholdsForm() {
  const current = useTreasuryQuery(["settings"], getThresholds);
  if (current.data === undefined) return <ErrorNote error={current.error} />;
  return <ThresholdsFields initial={current.data} />;
}

function ThresholdsFields({ initial }: { readonly initial: Thresholds }) {
  const { t } = useTranslation();
  const api = useApi();
  const [values, setValues] = useState(initial);
  const save = useTreasuryWrite(async () => { await saveThresholds(api, values); });
  function submit(event: SubmitEvent) {
    event.preventDefault();
    save.mutate(undefined);
  }
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-4">
      <p className="w-full">{t("tresorerie.thresholdsNote")}</p>
      {THRESHOLDS.map((name) => (
        <TextField
          key={name}
          label={t(`tresorerie.thresholds.${name}`)}
          inputMode="decimal"
          value={values[name] ?? ""}
          onChange={(e) => {
            const text = e.target.value.trim().replace(",", ".");
            setValues({ ...values, [name]: text === "" ? null : text });
          }}
        />
      ))}
      <Button type="submit" disabled={save.isPending}>{t("tresorerie.saveThresholds")}</Button>
      {save.isSuccess && <p role="status">{t("tresorerie.saved")}</p>}
      <ErrorNote error={save.error} />
    </form>
  );
}
