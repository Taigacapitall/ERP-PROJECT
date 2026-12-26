import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { downloadBlob } from "@/components/data-table/export/download";
import { Button } from "@/components/ui/button";
import { SelectField, TextField } from "@/features/ventes/components/fields";
import { ScreenHeader } from "@/features/ventes/components/ScreenHeader";

import { balanceSheet, exportReport, generalLedger, incomeStatement, trialBalance, type ExportName, type Range } from "./api";
import { accountingKey, amountCell, cell, useAccountingAccess, useMoney } from "./hooks";
import { ErrorNote, Table } from "./shared";

type Kind = Exclude<ExportName, "journal">;
const KINDS = ["trial-balance", "general-ledger", "balance-sheet", "income-statement"] as const;
const COLUMNS = ["opening_debit", "opening_credit", "period_debit", "period_credit", "closing_debit", "closing_credit"] as const;

export function ReportsScreen() {
  const { entrepriseId } = useAccountingAccess();
  return <ReportsView key={entrepriseId} />;
}

function ReportsView() {
  const { t } = useTranslation();
  const api = useApi();
  const year = String(new Date().getFullYear());
  const [kind, setKind] = useState<Kind>("trial-balance");
  const [from, setFrom] = useState(`${year}-01-01`);
  const [to, setTo] = useState(`${year}-12-31`);
  const [prefix, setPrefix] = useState("");
  const range: Range = { date_from: from, date_to: to };
  const download = useMutation({
    mutationFn: async (name: ExportName) => {
      downloadBlob(await exportReport(api, name, range, prefix), `${name}.xlsx`);
    },
  });

  return (
    <div className="flex flex-col gap-4">
      <ScreenHeader title={t("accounting.reports.title")} />
      <p className="text-t-legende font-semibold text-titre">{t("accounting.reports.notice")}</p>
      <div className="flex flex-wrap items-end gap-3">
        <SelectField label={t("accounting.reports.kind")} value={kind} onChange={(e) => { setKind(e.target.value as Kind); }}>
          {KINDS.map((item) => (
            <option key={item} value={item}>{t(`accounting.reports.names.${item}`)}</option>
          ))}
        </SelectField>
        {kind !== "balance-sheet" && (
          <TextField label={t("accounting.reports.from")} type="date" value={from} onChange={(e) => { setFrom(e.target.value); }} />
        )}
        <TextField label={t("accounting.reports.to")} type="date" value={to} onChange={(e) => { setTo(e.target.value); }} />
        {kind === "general-ledger" && (
          <TextField label={t("accounting.reports.prefix")} inputMode="numeric" value={prefix} onChange={(e) => { setPrefix(e.target.value.trim()); }} />
        )}
        <Button variant="contour" disabled={download.isPending} onClick={() => { download.mutate(kind); }}>{t("accounting.reports.export")}</Button>
        <Button variant="contour" disabled={download.isPending} onClick={() => { download.mutate("journal"); }}>{t("accounting.reports.exportJournal")}</Button>
      </div>
      <ErrorNote error={download.error} />
      {from !== "" && to !== "" && <Report kind={kind} range={range} prefix={prefix} />}
    </div>
  );
}

function Report({ kind, range, prefix }: { readonly kind: Kind; readonly range: Range; readonly prefix: string }) {
  const { entrepriseId } = useAccountingAccess();
  const { t } = useTranslation();
  const api = useApi();
  const money = useMoney();
  const query = useQuery({
    queryKey: accountingKey(entrepriseId, "report", kind, range.date_from, range.date_to, prefix),
    queryFn: async () => {
      if (kind === "trial-balance") return { kind, data: await trialBalance(api, range) };
      if (kind === "general-ledger") return { kind, data: await generalLedger(api, range, prefix) };
      const data = kind === "balance-sheet" ? await balanceSheet(api, range.date_to) : await incomeStatement(api, range);
      return { kind: "statement" as const, data };
    },
  });
  if (query.error !== null) return <ErrorNote error={query.error} />;
  if (query.data === undefined) return <p className="text-texte">{t("accounting.loading")}</p>;
  const report = query.data;
  const label = t(`accounting.reports.names.${kind}`);

  if (report.kind === "trial-balance") {
    const { rows, totals, currency, balanced } = report.data;
    return (
      <>
        <p className="text-texte">{t(balanced ? "accounting.reports.balanced" : "accounting.reports.unbalanced")}</p>
        <Table label={label} headers={[t("accounting.entry.account"), ...COLUMNS.map((c) => t(`accounting.reports.columns.${c}`))]}>
          {rows.map((row) => (
            <tr key={row.code}>
              <td className={cell}>{`${row.code} · ${row.name}`}</td>
              {COLUMNS.map((c) => <td key={c} className={amountCell}>{money(row[c], currency)}</td>)}
            </tr>
          ))}
          <tr className="font-semibold">
            <td className={cell}>{t("accounting.reports.total")}</td>
            {COLUMNS.map((c) => <td key={c} className={amountCell}>{money(totals[c], currency)}</td>)}
          </tr>
        </Table>
      </>
    );
  }
  if (report.kind === "general-ledger") {
    const { accounts, currency } = report.data;
    return (
      <Table label={label} headers={[t("accounting.entry.number"), t("accounting.entry.label"), t("accounting.debit"), t("accounting.credit"), t("accounting.reports.balance")]}>
        {accounts.flatMap((account) => [
          <tr key={account.code} className="font-semibold">
            <td className={cell} colSpan={4}>{`${account.code} · ${account.name}`}</td>
            <td className={amountCell}>{money(account.opening_balance, currency)}</td>
          </tr>,
          ...account.lines.map((line, index) => (
            <tr key={`${account.code}-${String(index)}`}>
              <td className={cell}>{line.number}</td>
              <td className={cell}>{line.label}</td>
              <td className={amountCell}>{money(line.debit, currency)}</td>
              <td className={amountCell}>{money(line.credit, currency)}</td>
              <td className={amountCell}>{money(line.balance, currency)}</td>
            </tr>
          )),
        ])}
      </Table>
    );
  }
  const statement = report.data;
  return (
    <>
      {statement.balanced === false && <p role="alert" className="font-semibold text-titre">{t("accounting.reports.unbalanced")}</p>}
      <Table label={label} headers={[t("accounting.reports.heading"), t("accounting.reports.amount")]}>
        {statement.lines.map((line) => (
          <tr key={line.code}>
            <td className={cell}>{`${line.code} · ${line.label}`}</td>
            <td className={amountCell}>{money(line.value, statement.currency)}</td>
          </tr>
        ))}
      </Table>
    </>
  );
}
