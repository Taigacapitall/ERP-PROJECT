import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/features/ventes/components/ConfirmDialog";
import { SelectField, TextField } from "@/features/ventes/components/fields";
import { ScreenHeader } from "@/features/ventes/components/ScreenHeader";
import { useIntent } from "@/features/ventes/hooks/useIntent";
import { formatDate } from "@/lib/format";

import { closeYear, createAccount, createJournal, createYear, getPeriods, listAccounts, listJournals, lockUntil } from "./api";
import { accountingKey, cell, useAccountingAccess } from "./hooks";
import { ErrorNote, Table } from "./shared";

/** En minuscules ici ; le serveur attend la forme majuscule. */
const JOURNAL_KINDS = ["sales", "purchases", "cash", "bank", "misc", "payroll", "fixed_assets"] as const;

export function SetupScreen() {
  const { entrepriseId } = useAccountingAccess();
  return <SetupView key={entrepriseId} />;
}

function useRefresh() {
  const client = useQueryClient();
  const { entrepriseId } = useAccountingAccess();
  return () => void client.invalidateQueries({ queryKey: accountingKey(entrepriseId) });
}

function SetupView() {
  return (
    <div className="flex flex-col gap-8">
      <Periods />
      <Journals />
      <Accounts />
    </div>
  );
}

function Periods() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const refresh = useRefresh();
  const intent = useIntent();
  const { entrepriseId, canAdmin } = useAccountingAccess();
  const [year, setYear] = useState("");
  const [until, setUntil] = useState("");
  const [confirm, setConfirm] = useState<{ readonly type: "close" | "lock"; readonly value: string } | null>(null);
  const periods = useQuery({ queryKey: accountingKey(entrepriseId, "periods"), queryFn: () => getPeriods(api) });
  const act = useMutation({
    mutationFn: async (action: { readonly type: "close" | "lock" | "year"; readonly value: string }) => {
      if (action.type === "year") await createYear(api, Number(action.value));
      else if (action.type === "lock") await lockUntil(api, action.value);
      else await closeYear(api, action.value, intent.forPayload(action).idempotencyKey);
    },
    onSuccess: () => {
      intent.done();
      refresh();
    },
    onSettled: () => { setConfirm(null); },
  });
  const locked = periods.data?.locked_until ?? null;

  return (
    <section className="flex flex-col gap-3">
      <ScreenHeader title={t("accounting.setup.periods")} />
      <ErrorNote error={periods.error ?? act.error} />
      {locked !== null && <p className="text-texte">{t("accounting.setup.lockedUntil", { date: formatDate(locked, i18n.language) })}</p>}
      <Table label={t("accounting.setup.periods")} headers={[t("accounting.setup.year"), t("accounting.entry.state"), t("accounting.setup.action")]}>
        {periods.data?.fiscal_years.map((item) => (
          <tr key={item.code}>
            <td className={cell}>{item.code}</td>
            <td className={cell}>{t(item.status === "OPEN" ? "accounting.setup.open" : "accounting.setup.closed")}</td>
            <td className={cell}>
              {canAdmin && item.status === "OPEN" && (
                <Button variant="contour" onClick={() => { setConfirm({ type: "close", value: item.code }); }}>{t("accounting.setup.close")}</Button>
              )}
            </td>
          </tr>
        ))}
      </Table>
      {canAdmin && (
        <div className="flex flex-wrap items-end gap-3">
          <TextField label={t("accounting.setup.newYear")} inputMode="numeric" value={year} onChange={(e) => { setYear(e.target.value); }} />
          <Button variant="contour" disabled={!/^\d{4}$/.test(year)} onClick={() => { act.mutate({ type: "year", value: year }); }}>{t("accounting.setup.add")}</Button>
          <TextField label={t("accounting.setup.lockDate")} type="date" value={until} onChange={(e) => { setUntil(e.target.value); }} />
          <Button variant="contour" disabled={until === ""} onClick={() => { setConfirm({ type: "lock", value: until }); }}>{t("accounting.setup.lock")}</Button>
        </div>
      )}
      {confirm !== null && (
        <ConfirmDialog
          open
          title={t(confirm.type === "close" ? "accounting.setup.closeTitle" : "accounting.setup.lockTitle", { value: confirm.value })}
          description={t("accounting.setup.irreversible")}
          confirmLabel={t(confirm.type === "close" ? "accounting.setup.close" : "accounting.setup.lock")}
          busy={act.isPending}
          onConfirm={() => { act.mutate(confirm); }}
          onCancel={() => { setConfirm(null); }}
        />
      )}
    </section>
  );
}

function Journals() {
  const { t } = useTranslation();
  const api = useApi();
  const refresh = useRefresh();
  const { entrepriseId, canAdmin } = useAccountingAccess();
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [kind, setKind] = useState<string>("misc");
  const journals = useQuery({ queryKey: accountingKey(entrepriseId, "journals"), queryFn: () => listJournals(api) });
  const add = useMutation({ mutationFn: () => createJournal(api, { code, name, kind: kind.toUpperCase() }), onSuccess: refresh });
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    add.mutate();
  };
  return (
    <section className="flex flex-col gap-3">
      <ScreenHeader title={t("accounting.setup.journals")} />
      <ErrorNote error={journals.error ?? add.error} />
      <Table label={t("accounting.setup.journals")} headers={[t("accounting.setup.code"), t("accounting.setup.name"), t("accounting.entry.currency")]}>
        {journals.data?.map((item) => (
          <tr key={item.code}>
            <td className={cell}>{item.code}</td>
            <td className={cell}>{item.name}</td>
            <td className={cell}>{item.currency}</td>
          </tr>
        ))}
      </Table>
      {canAdmin && (
        <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
          <TextField label={t("accounting.setup.code")} value={code} required onChange={(e) => { setCode(e.target.value.toUpperCase()); }} />
          <TextField label={t("accounting.setup.name")} value={name} required onChange={(e) => { setName(e.target.value); }} />
          <SelectField label={t("accounting.setup.kind")} value={kind} onChange={(e) => { setKind(e.target.value); }}>
            {JOURNAL_KINDS.map((item) => <option key={item} value={item}>{t(`accounting.setup.kinds.${item}`)}</option>)}
          </SelectField>
          <Button type="submit" disabled={add.isPending}>{t("accounting.setup.add")}</Button>
        </form>
      )}
    </section>
  );
}

function Accounts() {
  const { t } = useTranslation();
  const api = useApi();
  const refresh = useRefresh();
  const { entrepriseId, canAdmin } = useAccountingAccess();
  const [prefix, setPrefix] = useState("");
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const list = useInfiniteQuery({
    queryKey: accountingKey(entrepriseId, "accounts", prefix),
    queryFn: ({ pageParam }) => listAccounts(api, prefix, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
  });
  const add = useMutation({ mutationFn: () => createAccount(api, code, name), onSuccess: refresh });
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    add.mutate();
  };
  return (
    <section className="flex flex-col gap-3">
      <ScreenHeader title={t("accounting.setup.chart")} />
      <TextField label={t("accounting.reports.prefix")} inputMode="numeric" value={prefix} onChange={(e) => { setPrefix(e.target.value.replace(/\D/g, "")); }} />
      <ErrorNote error={list.error ?? add.error} />
      <Table label={t("accounting.setup.chart")} headers={[t("accounting.setup.code"), t("accounting.setup.name")]}>
        {list.data?.pages.flatMap((page) => page.items).map((item) => (
          <tr key={item.code}>
            <td className={cell}>{item.code}</td>
            <td className={cell}>{item.name}</td>
          </tr>
        ))}
      </Table>
      {list.hasNextPage && <Button variant="contour" onClick={() => { void list.fetchNextPage(); }}>{t("accounting.more")}</Button>}
      {canAdmin && (
        <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
          <TextField label={t("accounting.setup.code")} inputMode="numeric" value={code} required onChange={(e) => { setCode(e.target.value); }} />
          <TextField label={t("accounting.setup.name")} value={name} required onChange={(e) => { setName(e.target.value); }} />
          <Button type="submit" disabled={add.isPending}>{t("accounting.setup.add")}</Button>
        </form>
      )}
    </section>
  );
}
