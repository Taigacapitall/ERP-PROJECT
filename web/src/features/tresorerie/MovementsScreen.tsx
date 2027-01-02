import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { downloadBlob } from "@/components/data-table/export/download";
import { frTresorerie } from "@/i18n/locales/tresorerie.fr";
import { amountCell, cell, useMoney } from "@/features/accounting/hooks";
import { ErrorNote, Table } from "@/features/accounting/shared";
import { SelectField, TextField } from "@/features/ventes/components/fields";
import { useIntent } from "@/features/ventes/hooks/useIntent";

import { approve, exportReport, getAttachment, getReport, listAccounts, reject, reverse, type Filters, type Movement } from "./api";
import { ALL_CATEGORIES, type Category } from "./categories";
import { useTreasury, useTreasuryQuery, useTreasuryWrite } from "./hooks";
import { StatementsPanel } from "./StatementsPanel";

const STATUSES = Object.keys(frTresorerie.statuses) as (keyof typeof frTresorerie.statuses)[];
const GROUPS = ["by_category", "by_person"] as const;
type Action = "approve" | "reject" | "reverse";

export function MovementsScreen() {
  const { t } = useTranslation();
  const api = useApi();
  const money = useMoney();
  const access = useTreasury();
  const intent = useIntent();
  const [filters, setFilters] = useState<Filters>({});
  const [note, setNote] = useState("");
  const [statements, setStatements] = useState(false);
  const accounts = useTreasuryQuery(["accounts"], listAccounts);
  const report = useTreasuryQuery(["movements", filters], (client) => getReport(client, filters), access.canReport);
  const act = useTreasuryWrite(
    async (value: { action: Action; id: string }) => {
      const key = intent.forPayload({ ...value, note }).idempotencyKey;
      if (value.action === "approve") await approve(api, value.id, key);
      else if (value.action === "reject") await reject(api, value.id, note, key);
      else await reverse(api, value.id, note, key);
    },
    () => { intent.done(); setNote(""); },
  );
  const download = useTreasuryWrite(async (movement: Movement | null) => {
    if (movement === null) downloadBlob(await exportReport(api, filters), "tresorerie.xlsx");
    else downloadBlob(await getAttachment(api, movement.id), `justificatif-${movement.id}`);
  });

  function set(name: keyof Filters, value: string) {
    const next = Object.entries({ ...filters, [name]: value }).filter(([, text]) => text !== "");
    setFilters(Object.fromEntries(next));
  }
  const label = (code: string) => t(`tresorerie.categories.${code as Category}`);

  if (!access.canReport) return <p>{t("tresorerie.noRight")}</p>;
  const toggle = (
    <Button variant="contour" onClick={() => { setStatements(!statements); }}>
      {t(statements ? "tresorerie.statements.back" : "tresorerie.statements.open")}
    </Button>
  );
  if (statements) {
    return (
      <div className="flex min-w-0 flex-col gap-4">
        <div className="self-start">{toggle}</div>
        <StatementsPanel />
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-4">
      <div className="self-start">{toggle}</div>
      <div className="flex flex-wrap items-end gap-4">
        <TextField label={t("tresorerie.from")} type="date" value={filters.date_from ?? ""} onChange={(e) => { set("date_from", e.target.value); }} />
        <TextField label={t("tresorerie.to")} type="date" value={filters.date_to ?? ""} onChange={(e) => { set("date_to", e.target.value); }} />
        <SelectField label={t("tresorerie.account")} value={filters.account_id ?? ""} onChange={(e) => { set("account_id", e.target.value); }}>
          <option value="">{t("tresorerie.all")}</option>
          {accounts.data?.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </SelectField>
        <SelectField label={t("tresorerie.category")} value={filters.category ?? ""} onChange={(e) => { set("category", e.target.value); }}>
          <option value="">{t("tresorerie.all")}</option>
          {ALL_CATEGORIES.map((code) => <option key={code} value={code}>{label(code)}</option>)}
        </SelectField>
        <TextField label={t("tresorerie.person")} value={filters.person ?? ""} onChange={(e) => { set("person", e.target.value); }} />
        <SelectField label={t("tresorerie.state")} value={filters.status ?? ""} onChange={(e) => { set("status", e.target.value); }}>
          <option value="">{t("tresorerie.all")}</option>
          {STATUSES.map((code) => <option key={code} value={code}>{t(`tresorerie.statuses.${code}`)}</option>)}
        </SelectField>
        <Button variant="contour" disabled={download.isPending} onClick={() => { download.mutate(null); }}>{t("tresorerie.export")}</Button>
      </div>
      <ErrorNote error={report.error ?? act.error ?? download.error} />
      {report.isPending && <p role="status">{t("tresorerie.loading")}</p>}
      {report.data?.totals.map((total) => (
        <p key={total.currency} className="font-semibold text-titre">
          {t("tresorerie.totals", { received: money(total.received, total.currency), spent: money(total.spent, total.currency) })}
        </p>
      ))}
      {GROUPS.map((group) => {
        const lines = report.data?.[group] ?? [];
        const title = t(group === "by_category" ? "tresorerie.byCategory" : "tresorerie.byPerson");
        return lines.length === 0 ? null : (
          <Table key={group} label={title} headers={[title, t("tresorerie.amount")]}>
            {lines.map((line) => (
              <tr key={`${line.label}-${line.currency}`}>
                <td className={cell}>{group === "by_category" ? label(line.label) : line.label}</td>
                <td className={amountCell}>{money(line.amount, line.currency)}</td>
              </tr>
            ))}
          </Table>
        );
      })}
      {access.canApprove && <TextField label={t("tresorerie.note")} value={note} onChange={(e) => { setNote(e.target.value); }} />}
      {report.data?.items.length === 0 && <p>{t("tresorerie.empty")}</p>}
      {report.data !== undefined && report.data.items.length > 0 && (
        <Table label={t("tresorerie.movements.title")} headers={[t("tresorerie.date"), t("tresorerie.account"), t("tresorerie.amount"), t("tresorerie.category"), t("tresorerie.who"), t("tresorerie.reason"), t("tresorerie.author"), t("tresorerie.state"), t("tresorerie.action")]}>
          {report.data.items.map((row) => (
            <tr key={row.id}>
              <td className={cell}>{row.movement_date}</td>
              <td className={cell}>{row.account_name}</td>
              <td className={amountCell}>{`${row.direction === "IN" ? "+" : "−"} ${money(row.amount, row.currency)}`}</td>
              <td className={cell}>{label(row.category)}</td>
              <td className={cell}>{row.counterparty}</td>
              <td className={cell}>{row.reason}</td>
              <td className={cell}>{row.created_by}</td>
              <td className={cell}>{t(`tresorerie.statuses.${row.status}`)}{row.approved_by === null ? "" : ` (${row.approved_by})`}</td>
              <td className={cell}>
                <div className="flex flex-wrap gap-2">
                  {row.has_attachment && (
                    <Button variant="contour" onClick={() => { download.mutate(row); }}>{t("tresorerie.attachment")}</Button>
                  )}
                  {access.canApprove && row.status === "PENDING" && (
                    <>
                      <Button disabled={act.isPending} onClick={() => { act.mutate({ action: "approve", id: row.id }); }}>{t("tresorerie.approve")}</Button>
                      <Button variant="contour" disabled={act.isPending} onClick={() => { act.mutate({ action: "reject", id: row.id }); }}>{t("tresorerie.reject")}</Button>
                    </>
                  )}
                  {access.canApprove && row.status === "VALIDATED" && !row.reversed && row.reverses_id === null && row.source_type !== "sales_payment" && (
                    <Button variant="contour" disabled={act.isPending || note.trim() === ""} onClick={() => { act.mutate({ action: "reverse", id: row.id }); }}>{t("tresorerie.reverse")}</Button>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </Table>
      )}
    </div>
  );
}
