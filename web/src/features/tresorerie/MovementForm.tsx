import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { ErrorNote } from "@/features/accounting/shared";
import { decimal, today } from "@/features/achats/hooks";
import { SelectField, TextField } from "@/features/ventes/components/fields";
import { useIntent } from "@/features/ventes/hooks/useIntent";

import { recordMovement, type Account } from "./api";
import { ACCEPT, IN_CATEGORIES, OUT_CATEGORIES } from "./categories";
import { readAttachment, useTreasuryWrite } from "./hooks";

const KINDS = ["out", "in", "transfer"] as const;
type Kind = (typeof KINDS)[number];

export function MovementForm({ accounts }: { readonly accounts: readonly Account[] }) {
  const { t } = useTranslation();
  const api = useApi();
  const intent = useIntent();
  const active = accounts.filter((a) => a.active);
  const [kind, setKind] = useState<Kind>("out");
  const [account, setAccount] = useState("");
  const [target, setTarget] = useState("");
  const [amount, setAmount] = useState("");
  const [received, setReceived] = useState("");
  const [date, setDate] = useState(today);
  const [category, setCategory] = useState("autre_depense");
  const [counterparty, setCounterparty] = useState("");
  const [reason, setReason] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const categories = kind === "in" ? IN_CATEGORIES : OUT_CATEGORIES.filter((c) => c !== "fournisseur");
  const exchange = kind === "transfer"
    && active.find((a) => a.id === account)?.currency !== active.find((a) => a.id === target)?.currency
    && account !== "" && target !== "";
  const save = useTreasuryWrite(
    async () => {
      const payload = {
        type: kind,
        account_id: account,
        to_account_id: kind === "transfer" ? target : null,
        amount: decimal(amount),
        to_amount: exchange ? decimal(received) : null,
        movement_date: date,
        category: kind === "transfer" ? "transfert" : category,
        counterparty: kind === "transfer" ? "" : counterparty,
        reason,
        attachment: await readAttachment(file),
      };
      const { id, idempotencyKey } = intent.forPayload(payload);
      await recordMovement(api, { id, ...payload }, idempotencyKey);
    },
    () => {
      intent.done();
      setAmount("");
      setReceived("");
      setReason("");
      setCounterparty("");
      setFile(null);
    },
  );
  function submit(event: SubmitEvent) {
    event.preventDefault();
    save.mutate(undefined);
  }
  const options = active.map((a) => <option key={a.id} value={a.id}>{`${a.name} (${a.currency})`}</option>);
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-4">
      <h2 className="w-full font-semibold text-titre">{t("tresorerie.newMovement")}</h2>
      <SelectField label={t("tresorerie.type")} value={kind} onChange={(e) => {
        const next = e.target.value as Kind;
        setKind(next);
        setCategory(next === "in" ? "autre_recette" : "autre_depense");
      }}>
        {KINDS.map((code) => <option key={code} value={code}>{t(`tresorerie.types.${code}`)}</option>)}
      </SelectField>
      <SelectField label={t("tresorerie.account")} value={account} required onChange={(e) => { setAccount(e.target.value); }}>
        <option value="">{t("tresorerie.chooseAccount")}</option>
        {options}
      </SelectField>
      {kind === "transfer" && (
        <SelectField label={t("tresorerie.toAccount")} value={target} required onChange={(e) => { setTarget(e.target.value); }}>
          <option value="">{t("tresorerie.chooseAccount")}</option>
          {options}
        </SelectField>
      )}
      <TextField label={t("tresorerie.amount")} inputMode="decimal" value={amount} required onChange={(e) => { setAmount(e.target.value); }} />
      {exchange && (
        <TextField label={t("tresorerie.receivedAmount")} inputMode="decimal" value={received} required onChange={(e) => { setReceived(e.target.value); }} />
      )}
      <TextField label={t("tresorerie.date")} type="date" value={date} required onChange={(e) => { setDate(e.target.value); }} />
      {kind !== "transfer" && (
        <>
          <SelectField label={t("tresorerie.category")} value={category} onChange={(e) => { setCategory(e.target.value); }}>
            {categories.map((code) => <option key={code} value={code}>{t(`tresorerie.categories.${code}`)}</option>)}
          </SelectField>
          <TextField label={t(kind === "in" ? "tresorerie.payer" : "tresorerie.payee")} value={counterparty} required onChange={(e) => { setCounterparty(e.target.value); }} />
        </>
      )}
      <TextField label={t("tresorerie.reason")} value={reason} required onChange={(e) => { setReason(e.target.value); }} />
      <TextField label={t("tresorerie.attachment")} type="file" accept={ACCEPT} onChange={(e) => { setFile(e.target.files?.[0] ?? null); }} />
      <Button type="submit" disabled={save.isPending}>{t("tresorerie.save")}</Button>
      {save.isSuccess && <p role="status">{t("tresorerie.saved")}</p>}
      <ErrorNote error={save.error} />
    </form>
  );
}
