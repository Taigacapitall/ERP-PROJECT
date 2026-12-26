import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { TextField } from "@/features/ventes/components/fields";
import { FormDialog } from "@/features/ventes/components/FormDialog";
import { ScreenHeader } from "@/features/ventes/components/ScreenHeader";
import { useIntent } from "@/features/ventes/hooks/useIntent";
import { formatDate } from "@/lib/format";

import { listEntries, reverseEntry, type EntryItem } from "./api";
import { EntryDialog } from "./EntryDialog";
import { accountingKey, amountCell, cell, useAccountingAccess, useMoney } from "./hooks";
import { ErrorNote, Table } from "./shared";

export function EntriesScreen() {
  const { entrepriseId } = useAccountingAccess();
  return <EntriesView key={entrepriseId} />;
}

function EntriesView() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const money = useMoney();
  const client = useQueryClient();
  const { entrepriseId, canPost } = useAccountingAccess();
  const [creating, setCreating] = useState(false);
  const [reversing, setReversing] = useState<EntryItem | null>(null);
  const list = useInfiniteQuery({
    queryKey: accountingKey(entrepriseId, "entries"),
    queryFn: ({ pageParam }) => listEntries(api, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
  });
  const entries = list.data?.pages.flatMap((page) => page.items) ?? [];
  const refresh = () => {
    setCreating(false);
    setReversing(null);
    void client.invalidateQueries({ queryKey: accountingKey(entrepriseId) });
  };

  return (
    <div className="flex flex-col gap-4">
      <ScreenHeader
        title={t("accounting.entries.title")}
        actions={canPost ? <Button onClick={() => { setCreating(true); }}>{t("accounting.entry.new")}</Button> : undefined}
      />
      <ErrorNote error={list.error} />
      {list.isSuccess && entries.length === 0 && <p className="text-texte">{t("accounting.entries.empty")}</p>}
      <Table
        label={t("accounting.entries.title")}
        headers={[t("accounting.entry.number"), t("accounting.entry.date"), t("accounting.entry.label"), t("accounting.debit"), t("accounting.entry.state")]}
      >
        {entries.map((entry) => (
          <tr key={entry.id}>
            <td className={cell}>{entry.number}</td>
            <td className={cell}>{formatDate(entry.entry_date, i18n.language)}</td>
            <td className={cell}>
              {entry.label}
              <ul className="text-t-legende">
                {entry.lines.map((line, index) => (
                  <li key={index}>
                    {`${line.account_code} · ${t("accounting.debit")} ${money(line.debit, entry.company_currency)} · ${t("accounting.credit")} ${money(line.credit, entry.company_currency)}`}
                  </li>
                ))}
              </ul>
            </td>
            <td className={amountCell}>{money(entry.total_debit, entry.company_currency)}</td>
            <td className={cell}>
              {entry.reversed_by !== null ? t("accounting.entry.reversed") : null}
              {entry.reversal_of !== null ? t("accounting.entry.reversal") : null}
              {canPost && entry.reversed_by === null && entry.reversal_of === null && entry.kind === "NORMAL" && (
                <Button variant="contour" onClick={() => { setReversing(entry); }}>{t("accounting.entry.reverse")}</Button>
              )}
            </td>
          </tr>
        ))}
      </Table>
      {list.hasNextPage && (
        <Button variant="contour" onClick={() => { void list.fetchNextPage(); }}>{t("accounting.more")}</Button>
      )}
      {creating && <EntryDialog onClose={() => { setCreating(false); }} onPosted={refresh} />}
      {reversing !== null && <ReverseDialog entry={reversing} onClose={() => { setReversing(null); }} onDone={refresh} />}
    </div>
  );
}

function ReverseDialog({ entry, onClose, onDone }: { readonly entry: EntryItem; readonly onClose: () => void; readonly onDone: () => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const intent = useIntent();
  const [reason, setReason] = useState("");
  const save = useMutation({
    mutationFn: () => reverseEntry(api, entry.id, reason, intent.forPayload([entry.id, reason]).idempotencyKey),
    onSuccess: onDone,
  });
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    save.mutate();
  };
  return (
    <FormDialog title={t("accounting.reverse.heading", { number: entry.number })} description={t("accounting.reverse.help")} onClose={onClose} busy={save.isPending}>
      <form onSubmit={submit} className="flex flex-col gap-3">
        <TextField label={t("accounting.reverse.reason")} value={reason} required onChange={(e) => { setReason(e.target.value); }} />
        <ErrorNote error={save.error} />
        <Button type="submit" disabled={save.isPending}>{t("accounting.reverse.confirm")}</Button>
      </form>
    </FormDialog>
  );
}
