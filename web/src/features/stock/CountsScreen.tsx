import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { ErrorNote, Table } from "@/features/accounting/shared";
import { ConfirmDialog } from "@/features/ventes/components/ConfirmDialog";
import { SelectField, TextField } from "@/features/ventes/components/fields";
import { ScreenHeader } from "@/features/ventes/components/ScreenHeader";
import { useIntent } from "@/features/ventes/hooks/useIntent";
import { formatDate } from "@/lib/format";

import { allActiveItems, cancelCount, getCount, listCounts, listWarehouses, openCount, recordCount, validateCount, type Count, type CountLine } from "./api";
import { amountCell, cell, decimal, stockKey, today, useRefresh, useStockAccess } from "./hooks";

export function CountsScreen() {
  const { entrepriseId } = useStockAccess();
  return <CountsView key={entrepriseId} />;
}

function CountsView() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { entrepriseId, canCount } = useStockAccess();
  const [selected, setSelected] = useState<string | null>(null);
  const list = useInfiniteQuery({
    queryKey: stockKey(entrepriseId, "counts"),
    queryFn: ({ pageParam }) => listCounts(api, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
  });
  const counts = list.data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <div className="flex flex-col gap-4">
      <ScreenHeader title={t("stock.counts.heading")} />
      {canCount && <OpenForm onOpened={setSelected} />}
      <ErrorNote error={list.error} />
      {list.isSuccess && counts.length === 0 && <p className="text-texte">{t("stock.counts.empty")}</p>}
      <Table label={t("stock.counts.heading")} headers={[t("stock.date"), t("stock.warehouse"), t("stock.number"), t("stock.state"), t("stock.actions")]}>
        {counts.map((count) => (
          <tr key={count.id}>
            <td className={cell}>{formatDate(count.count_date, i18n.language)}</td>
            <td className={cell}>{count.warehouse_code}</td>
            <td className={cell}>{count.number}</td>
            <td className={cell}>{t(`stock.statuses.${count.status}`)}</td>
            <td className={cell}>
              <Button variant="contour" aria-expanded={selected === count.id} onClick={() => { setSelected(count.id); }}>{t("stock.counts.show")}</Button>
            </td>
          </tr>
        ))}
      </Table>
      {list.hasNextPage && <Button variant="contour" onClick={() => { void list.fetchNextPage(); }}>{t("stock.more")}</Button>}
      {selected !== null && <Sheet key={selected} countId={selected} />}
    </div>
  );
}

function OpenForm({ onOpened }: { readonly onOpened: (id: string) => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const intent = useIntent();
  const refresh = useRefresh();
  const { entrepriseId } = useStockAccess();
  const warehouses = useQuery({ queryKey: stockKey(entrepriseId, "warehouses"), queryFn: () => listWarehouses(api) });
  const [warehouse, setWarehouse] = useState("");
  const [date, setDate] = useState(today);
  const open = useMutation({
    mutationFn: () => {
      const content = { warehouse_code: warehouse, count_date: date, notes: "" };
      const { id, idempotencyKey } = intent.forPayload(content);
      return openCount(api, { id, ...content }, idempotencyKey);
    },
    onSuccess: (count) => {
      intent.done();
      refresh();
      onOpened(count.id);
    },
  });
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    open.mutate();
  };
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
      <SelectField label={t("stock.warehouse")} value={warehouse} required onChange={(e) => { setWarehouse(e.target.value); }}>
        <option value="">{t("stock.choose")}</option>
        {warehouses.data?.filter((entry) => entry.is_active).map((entry) => (
          <option key={entry.code} value={entry.code}>{`${entry.code} - ${entry.name}`}</option>
        ))}
      </SelectField>
      <TextField label={t("stock.date")} type="date" value={date} required onChange={(e) => { setDate(e.target.value); }} />
      <Button type="submit" disabled={open.isPending}>{t("stock.counts.open")}</Button>
      <ErrorNote error={warehouses.error ?? open.error} />
    </form>
  );
}

function Sheet({ countId }: { readonly countId: string }) {
  const { entrepriseId } = useStockAccess();
  const api = useApi();
  const count = useQuery({ queryKey: stockKey(entrepriseId, "count", countId), queryFn: () => getCount(api, countId) });
  return count.data === undefined ? <ErrorNote error={count.error} /> : <SheetView count={count.data} />;
}

function SheetView({ count }: { readonly count: Count }) {
  const { t } = useTranslation();
  const api = useApi();
  const refresh = useRefresh();
  const intent = useIntent();
  const { canCount } = useStockAccess();
  const [confirm, setConfirm] = useState<"validate" | "cancel" | null>(null);
  const draft = count.status === "DRAFT" && canCount;
  const act = useMutation({
    mutationFn: (action: "validate" | "cancel") =>
      action === "validate" ? validateCount(api, count.id, intent.forPayload(count.id).idempotencyKey) : cancelCount(api, count.id),
    onSuccess: () => {
      intent.done();
      refresh();
    },
    onSettled: () => { setConfirm(null); },
  });
  const moved = count.lines.some((line) => line.moved);
  const title = t("stock.counts.sheet", { warehouse: count.warehouse_code });

  return (
    <section className="flex flex-col gap-3">
      <ScreenHeader
        title={title}
        actions={draft ? (
          <>
            <Button onClick={() => { setConfirm("validate"); }}>{t("stock.counts.validate")}</Button>
            <Button variant="contour" onClick={() => { setConfirm("cancel"); }}>{t("stock.counts.cancel")}</Button>
          </>
        ) : undefined}
      />
      {count.status === "DRAFT" && moved && <p role="status" className="font-semibold text-titre">{t("stock.counts.moved")}</p>}
      <ErrorNote error={act.error} />
      <Table label={title} headers={[t("stock.item"), t("stock.counts.atOpening"), t("stock.counts.current"), t("stock.counts.counted")]}>
        {count.lines.map((line) => <Line key={line.item_code} countId={count.id} line={line} draft={draft} />)}
      </Table>
      {draft && <AddLine count={count} />}
      <ConfirmDialog
        open={confirm !== null}
        title={t(confirm === "cancel" ? "stock.counts.cancel" : "stock.counts.validate")}
        description={t(confirm === "cancel" ? "stock.counts.cancelHelp" : "stock.counts.validateHelp")}
        confirmLabel={t("stock.confirm")}
        busy={act.isPending}
        onConfirm={() => { if (confirm !== null) act.mutate(confirm); }}
        onCancel={() => { setConfirm(null); }}
      />
    </section>
  );
}

function Line({ countId, line, draft }: { readonly countId: string; readonly line: CountLine; readonly draft: boolean }) {
  const { t } = useTranslation();
  const api = useApi();
  const refresh = useRefresh();
  const [value, setValue] = useState(line.counted_quantity ?? "");
  const [cost, setCost] = useState(line.unit_cost ?? "");
  const save = useMutation({
    mutationFn: () =>
      recordCount(api, countId, { item_code: line.item_code, counted_quantity: decimal(value), unit_cost: cost.trim() === "" ? null : decimal(cost) }),
    onSuccess: refresh,
  });
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    save.mutate();
  };
  return (
    <tr>
      <td className={cell}>{line.item_code}</td>
      <td className={amountCell}>{line.theoretical_quantity}</td>
      <td className={amountCell}>{line.current_quantity}</td>
      <td className={cell}>
        {draft ? (
          <form onSubmit={submit} className="flex flex-wrap items-end gap-2">
            <TextField label={t("stock.counts.countedFor", { code: line.item_code })} inputMode="decimal" value={value} required onChange={(e) => { setValue(e.target.value); }} />
            {/^0(\.0+)?$/.test(line.current_quantity) && (
              <TextField label={t("stock.unitCost")} inputMode="decimal" value={cost} onChange={(e) => { setCost(e.target.value); }} />
            )}
            <Button type="submit" variant="contour" disabled={save.isPending}>{t("stock.save")}</Button>
            {line.counted_quantity !== null && <span className="text-t-legende">{t("stock.counts.saved", { quantity: line.counted_quantity })}</span>}
            <ErrorNote error={save.error} />
          </form>
        ) : (
          line.counted_quantity
        )}
      </td>
    </tr>
  );
}

/** Article trouvé sur place mais absent de la fiche (stock nul à l'ouverture). */
function AddLine({ count }: { readonly count: Count }) {
  const { t } = useTranslation();
  const api = useApi();
  const refresh = useRefresh();
  const { entrepriseId } = useStockAccess();
  const items = useQuery({ queryKey: stockKey(entrepriseId, "active-items"), queryFn: () => allActiveItems(api) });
  const [code, setCode] = useState("");
  const [quantity, setQuantity] = useState("");
  const [cost, setCost] = useState("");
  const add = useMutation({
    mutationFn: () =>
      recordCount(api, count.id, { item_code: code, counted_quantity: decimal(quantity), unit_cost: cost.trim() === "" ? null : decimal(cost) }),
    onSuccess: () => {
      setCode("");
      setQuantity("");
      setCost("");
      refresh();
    },
  });
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    add.mutate();
  };
  const listed = new Set(count.lines.map((line) => line.item_code));
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
      <SelectField label={t("stock.counts.otherItem")} value={code} required onChange={(e) => { setCode(e.target.value); }}>
        <option value="">{t("stock.choose")}</option>
        {items.data?.filter((item) => !listed.has(item.code)).map((item) => (
          <option key={item.code} value={item.code}>{`${item.code} - ${item.name}`}</option>
        ))}
      </SelectField>
      <TextField label={t("stock.counts.counted")} inputMode="decimal" value={quantity} required onChange={(e) => { setQuantity(e.target.value); }} />
      <TextField label={t("stock.unitCost")} inputMode="decimal" value={cost} onChange={(e) => { setCost(e.target.value); }} />
      <Button type="submit" variant="contour" disabled={add.isPending}>{t("stock.counts.add")}</Button>
      <ErrorNote error={items.error ?? add.error} />
    </form>
  );
}
