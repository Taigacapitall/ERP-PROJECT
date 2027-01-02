import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { amountCell, cell, useMoney } from "@/features/accounting/hooks";
import { ErrorNote, Table } from "@/features/accounting/shared";
import { decimal } from "@/features/achats/hooks";
import { SelectField, TextField } from "@/features/ventes/components/fields";
import { useIntent } from "@/features/ventes/hooks/useIntent";

import { closeAccount, explainClosing, listClosings, type Account, type Closing } from "./api";
import { useTreasuryQuery, useTreasuryWrite } from "./hooks";

/** Clôture à l'aveugle : le solde attendu n'apparaît qu'après l'enregistrement du comptage. */
export function ClosingPanel({ accounts }: { readonly accounts: readonly Account[] }) {
  const { t } = useTranslation();
  const api = useApi();
  const money = useMoney();
  const intent = useIntent();
  const closings = useTreasuryQuery(["closings"], listClosings);
  const [account, setAccount] = useState("");
  const [counted, setCounted] = useState("");
  const close = useTreasuryWrite(
    async () => {
      const payload = { account_id: account, counted: decimal(counted) };
      const { id, idempotencyKey } = intent.forPayload(payload);
      await closeAccount(api, { id, ...payload }, idempotencyKey);
    },
    () => { intent.done(); setCounted(""); },
  );
  function submit(event: SubmitEvent) {
    event.preventDefault();
    close.mutate(undefined);
  }
  const rows = closings.data ?? [];
  return (
    <section className="flex flex-col gap-3">
      <h2 className="font-semibold text-titre">{t("tresorerie.closing")}</h2>
      <form onSubmit={submit} className="flex flex-wrap items-end gap-4">
        <SelectField label={t("tresorerie.closingAccount")} value={account} required onChange={(e) => { setAccount(e.target.value); }}>
          <option value="">{t("tresorerie.chooseAccount")}</option>
          {accounts.filter((a) => a.active).map((a) => <option key={a.id} value={a.id}>{`${a.name} (${a.currency})`}</option>)}
        </SelectField>
        <TextField label={t("tresorerie.counted")} inputMode="decimal" value={counted} required onChange={(e) => { setCounted(e.target.value); }} />
        <Button type="submit" disabled={close.isPending}>{t("tresorerie.close")}</Button>
      </form>
      <ErrorNote error={closings.error ?? close.error} />
      {rows.filter((c) => c.status === "TO_EXPLAIN").map((c) => <Explain key={c.id} closing={c} />)}
      {rows.length > 0 && (
        <Table label={t("tresorerie.closing")} headers={[t("tresorerie.date"), t("tresorerie.account"), t("tresorerie.counted"), t("tresorerie.expected"), t("tresorerie.difference"), t("tresorerie.author"), t("tresorerie.explanation")]}>
          {rows.map((c) => (
            <tr key={c.id}>
              <td className={cell}>{c.closing_date}</td>
              <td className={cell}>{c.account_name}</td>
              <td className={amountCell}>{money(c.counted, c.currency)}</td>
              <td className={amountCell}>{money(c.expected, c.currency)}</td>
              <td className={amountCell}>{money(c.difference, c.currency)}</td>
              <td className={cell}>{c.counted_by}</td>
              <td className={cell}>{c.explanation}</td>
            </tr>
          ))}
        </Table>
      )}
    </section>
  );
}

function Explain({ closing }: { readonly closing: Closing }) {
  const { t } = useTranslation();
  const api = useApi();
  const money = useMoney();
  const intent = useIntent();
  const [text, setText] = useState("");
  const explain = useTreasuryWrite(async () => {
    await explainClosing(api, closing.id, text, intent.forPayload(text).idempotencyKey);
  }, intent.done);
  function submit(event: SubmitEvent) {
    event.preventDefault();
    explain.mutate(undefined);
  }
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-4">
      <TextField
        label={t("tresorerie.explainGap", { account: closing.account_name, amount: money(closing.difference, closing.currency) })}
        value={text}
        required
        onChange={(e) => { setText(e.target.value); }}
      />
      <Button type="submit" disabled={explain.isPending}>{t("tresorerie.explain")}</Button>
      <ErrorNote error={explain.error} />
    </form>
  );
}
