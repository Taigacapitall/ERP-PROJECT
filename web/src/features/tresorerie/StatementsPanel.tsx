import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { amountCell, cell, useMoney } from "@/features/accounting/hooks";
import { ErrorNote, Table } from "@/features/accounting/shared";
import { SelectField, TextField } from "@/features/ventes/components/fields";

import { importStatement, listAccounts, previewStatement, reconcile, removeStatement, type StatementPreview } from "./api";
import { ACCEPT_STATEMENT } from "./categories";
import { useTreasury, useTreasuryQuery, useTreasuryWrite } from "./hooks";

const FIELDS = ["date", "amount", "debit", "credit", "reference", "description", "currency"] as const;
type Mapping = StatementPreview["mapping"];

export function StatementsPanel() {
  const { t } = useTranslation();
  const api = useApi();
  const money = useMoney();
  const access = useTreasury();
  const accounts = useTreasuryQuery(["accounts"], listAccounts);
  const [account, setAccount] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [headerRow, setHeaderRow] = useState(1);
  const [monthFirst, setMonthFirst] = useState(false);
  const [preview, setPreview] = useState<StatementPreview | null>(null);
  const [mapping, setMapping] = useState<Mapping | null>(null);
  const [outcome, setOutcome] = useState<Awaited<ReturnType<typeof importStatement>> | null>(null);
  const result = useTreasuryQuery(["statements", account], (client) => reconcile(client, account), account !== "");
  const read = useTreasuryWrite(async (source: File) => {
    const found = await previewStatement(api, source, headerRow);
    setPreview(found);
    setMapping(found.mapping);
  });
  const send = useTreasuryWrite(async (value: { file: File; mapping: Mapping }) => {
    setOutcome(await importStatement(api, value.file, account, value.mapping, headerRow, monthFirst));
    setPreview(null);
  });
  const remove = useTreasuryWrite((id: string) => removeStatement(api, id));
  const currency = accounts.data?.find((a) => a.id === account)?.currency ?? "USD";
  const signed = (row: { direction: string; amount: string }) => `${row.direction === "IN" ? "+" : "−"} ${money(row.amount, currency)}`;
  const ready = mapping !== null && mapping.date !== null && (mapping.amount !== null || mapping.debit !== null || mapping.credit !== null);

  function reset() {
    setPreview(null);
    setOutcome(null);
  }
  function submit(event: SubmitEvent) {
    event.preventDefault();
    if (file !== null) read.mutate(file);
  }

  return (
    <section className="flex min-w-0 flex-col gap-4 [&_input]:max-w-full">
      <ErrorNote error={accounts.error ?? read.error ?? send.error ?? remove.error ?? result.error} />
      <form onSubmit={submit} className="flex flex-wrap items-end gap-4">
        <SelectField label={t("tresorerie.account")} value={account} required onChange={(e) => { setAccount(e.target.value); reset(); }}>
          <option value="">{t("tresorerie.chooseAccount")}</option>
          {accounts.data?.map((a) => <option key={a.id} value={a.id}>{`${a.name} (${a.currency})`}</option>)}
        </SelectField>
        {access.canRecord && (
          <>
            <TextField label={t("tresorerie.statements.file")} type="file" accept={ACCEPT_STATEMENT} required onChange={(e) => { setFile(e.target.files?.[0] ?? null); reset(); }} />
            <TextField label={t("tresorerie.statements.headerRow")} type="number" min={1} max={50} value={headerRow} onChange={(e) => { setHeaderRow(Number(e.target.value) || 1); reset(); }} />
            <Button type="submit" disabled={read.isPending || account === ""}>{t("tresorerie.statements.read")}</Button>
          </>
        )}
      </form>

      {preview !== null && mapping !== null && file !== null && (
        <div className="flex min-w-0 flex-col gap-3">
          <h2 className="font-semibold text-titre">{t("tresorerie.statements.columns", { count: preview.row_count })}</h2>
          <div className="flex flex-wrap items-end gap-4">
            {FIELDS.map((field) => (
              <SelectField key={field} label={t(`tresorerie.statements.fields.${field}`)} value={mapping[field] ?? ""} onChange={(e) => { setMapping({ ...mapping, [field]: e.target.value === "" ? null : Number(e.target.value) }); }}>
                <option value="">{t("tresorerie.statements.none")}</option>
                {preview.headers.map((header, index) => <option key={index} value={index}>{header || index + 1}</option>)}
              </SelectField>
            ))}
            <label className="flex min-h-9 items-center gap-2">
              <input type="checkbox" checked={monthFirst} onChange={(e) => { setMonthFirst(e.target.checked); }} />
              {t("tresorerie.statements.monthFirst")}
            </label>
          </div>
          <Table label={t("tresorerie.statements.sample")} headers={preview.headers}>
            {preview.rows.map((row, index) => (
              <tr key={index}>{preview.headers.map((_, column) => <td key={column} className={cell}>{row[column] ?? ""}</td>)}</tr>
            ))}
          </Table>
          <Button disabled={!ready || send.isPending} onClick={() => { send.mutate({ file, mapping }); }}>{t("tresorerie.statements.import")}</Button>
        </div>
      )}

      {outcome !== null && (
        <div role="status">
          <p>{t("tresorerie.statements.done", { added: outcome.added, known: outcome.already_known, rejected: outcome.rejected.length })}</p>
          <ul>
            {outcome.rejected.map((row) => <li key={row.line}>{t(`tresorerie.statements.rejected.${row.reason}`, { line: row.line })}</li>)}
          </ul>
        </div>
      )}

      {account !== "" && result.data !== undefined && (
        <>
          <Lines title={t("tresorerie.statements.missingInVorpal", { count: result.data.missing_in_vorpal.length })} rows={result.data.missing_in_vorpal.map((x) => ({ id: x.id, date: x.date, amount: signed(x), reference: x.reference, text: x.description }))} />
          <Lines title={t("tresorerie.statements.missingInStatement", { count: result.data.missing_in_statement.length })} rows={result.data.missing_in_statement.map((x) => ({ id: x.id, date: x.movement_date, amount: signed(x), reference: x.counterparty, text: x.reason }))} />
          <Lines title={t("tresorerie.statements.matched", { count: result.data.matched.length })} rows={result.data.matched.map(({ line, movement, by }) => ({ id: line.id, date: line.date, amount: signed(line), reference: line.reference, text: `${movement.reason} · ${t(`tresorerie.statements.by.${by}`)}` }))} />
          {result.data.batches.map((batch) => (
            <p key={batch.id} className="flex flex-wrap items-center gap-3">
              <span>{t("tresorerie.statements.batch", { file: batch.filename, start: batch.period_start, end: batch.period_end, count: batch.lines })}</span>
              {access.canAdmin && <Button variant="contour" disabled={remove.isPending} onClick={() => { setOutcome(null); remove.mutate(batch.id); }}>{t("tresorerie.statements.remove")}</Button>}
            </p>
          ))}
        </>
      )}
    </section>
  );
}

interface Row { readonly id: string; readonly date: string; readonly amount: string; readonly reference: string; readonly text: string }

function Lines({ title, rows }: { readonly title: string; readonly rows: readonly Row[] }) {
  const { t } = useTranslation();
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <h2 className="font-semibold text-titre">{title}</h2>
      {rows.length > 0 && (
        <Table label={title} headers={[t("tresorerie.date"), t("tresorerie.amount"), t("tresorerie.reference"), t("tresorerie.reason")]}>
          {rows.map((row) => (
            <tr key={row.id}>
              <td className={`${cell} whitespace-nowrap`}>{row.date}</td>
              <td className={`${amountCell} whitespace-nowrap`}>{row.amount}</td>
              <td className={cell}>{row.reference}</td>
              <td className={cell}>{row.text}</td>
            </tr>
          ))}
        </Table>
      )}
    </div>
  );
}
