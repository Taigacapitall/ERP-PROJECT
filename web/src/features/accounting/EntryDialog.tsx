import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { SelectField, TextField } from "@/features/ventes/components/fields";
import { FormDialog } from "@/features/ventes/components/FormDialog";
import { useIntent } from "@/features/ventes/hooks/useIntent";

import { listJournals, postEntry, type NewEntry } from "./api";
import { accountingKey, useAccountingAccess } from "./hooks";
import { ErrorNote } from "./shared";

interface Line {
  readonly account_code: string;
  readonly debit: string;
  readonly credit: string;
}

const CURRENCIES = ["USD", "CDF"] as const;
const EMPTY: Line = { account_code: "", debit: "", credit: "" };
const amount = (value: string) => (value.trim() === "" ? null : value.trim().replace(",", "."));

/** Saisie d'une écriture. L'équilibre est contrôlé par le SERVEUR : le front n'additionne rien. */
export function EntryDialog({ onClose, onPosted }: { readonly onClose: () => void; readonly onPosted: () => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const { entrepriseId } = useAccountingAccess();
  const intent = useIntent();
  const journals = useQuery({ queryKey: accountingKey(entrepriseId, "journals"), queryFn: () => listJournals(api) });
  const [journal, setJournal] = useState("");
  const [date, setDate] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [rate, setRate] = useState("");
  const [label, setLabel] = useState("");
  const [lines, setLines] = useState<readonly Line[]>([EMPTY, EMPTY]);

  const save = useMutation({
    mutationFn: async () => {
      const content = {
        journal_code: journal,
        entry_date: date,
        currency,
        exchange_rate: currency === "USD" ? null : amount(rate),
        label,
        reference: "",
        lines: lines.map((line) => ({
          account_code: line.account_code.trim(),
          debit: amount(line.debit),
          credit: amount(line.credit),
          label: "",
          partner_ref: null,
        })),
      };
      const { id, idempotencyKey } = intent.forPayload(content);
      const body: NewEntry = { id, ...content };
      return postEntry(api, body, idempotencyKey);
    },
    onSuccess: () => {
      intent.done();
      onPosted();
    },
  });
  const update = (index: number, patch: Partial<Line>) => {
    setLines((current) => current.map((line, i) => (i === index ? { ...line, ...patch } : line)));
  };
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    save.mutate();
  };

  return (
    <FormDialog wide title={t("accounting.entry.new")} description={t("accounting.entry.help")} onClose={onClose} busy={save.isPending}>
      <form onSubmit={submit} className="flex flex-col gap-3">
        <SelectField label={t("accounting.entry.journal")} value={journal} required onChange={(e) => { setJournal(e.target.value); }}>
          <option value="">{t("accounting.entry.choose")}</option>
          {journals.data?.map((item) => (
            <option key={item.code} value={item.code}>{`${item.code} · ${item.name}`}</option>
          ))}
        </SelectField>
        <TextField label={t("accounting.entry.date")} type="date" value={date} required onChange={(e) => { setDate(e.target.value); }} />
        <SelectField label={t("accounting.entry.currency")} value={currency} onChange={(e) => { setCurrency(e.target.value); }}>
          {CURRENCIES.map((code) => <option key={code} value={code}>{code}</option>)}
        </SelectField>
        {currency !== "USD" && (
          <TextField label={t("accounting.entry.rate")} inputMode="decimal" value={rate} required onChange={(e) => { setRate(e.target.value); }} />
        )}
        <TextField label={t("accounting.entry.label")} value={label} onChange={(e) => { setLabel(e.target.value); }} />
        {lines.map((line, index) => (
          <fieldset key={index} className="grid gap-2 sm:grid-cols-3">
            <legend className="text-t-legende font-semibold text-titre">{t("accounting.entry.line", { number: index + 1 })}</legend>
            <TextField label={t("accounting.entry.account")} inputMode="numeric" value={line.account_code} required onChange={(e) => { update(index, { account_code: e.target.value }); }} />
            <TextField label={t("accounting.debit")} inputMode="decimal" value={line.debit} onChange={(e) => { update(index, { debit: e.target.value }); }} />
            <TextField label={t("accounting.credit")} inputMode="decimal" value={line.credit} onChange={(e) => { update(index, { credit: e.target.value }); }} />
          </fieldset>
        ))}
        <ErrorNote error={save.error} />
        <div className="flex justify-between gap-2">
          <Button type="button" variant="contour" onClick={() => { setLines((current) => [...current, EMPTY]); }}>
            {t("accounting.entry.addLine")}
          </Button>
          <Button type="submit" disabled={save.isPending}>{t("accounting.entry.post")}</Button>
        </div>
      </form>
    </FormDialog>
  );
}
