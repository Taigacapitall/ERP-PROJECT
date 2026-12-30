import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { ErrorNote, Table } from "@/features/accounting/shared";
import { SelectField, TextField } from "@/features/ventes/components/fields";
import { FormDialog } from "@/features/ventes/components/FormDialog";
import { ScreenHeader } from "@/features/ventes/components/ScreenHeader";
import { useIntent } from "@/features/ventes/hooks/useIntent";
import { formatDate } from "@/lib/format";

import { allActiveItems, listMovements, listWarehouses, postMovement, type NewMovement } from "./api";
import { amountCell, cell, decimal, stockKey, today, useRefresh, useStockAccess } from "./hooks";

const KINDS = ["receipt", "issue", "transfer"] as const;

export function MovementsScreen() {
  const { entrepriseId } = useStockAccess();
  return <MovementsView key={entrepriseId} />;
}

function MovementsView() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const refresh = useRefresh();
  const { entrepriseId, canCreate } = useStockAccess();
  const [creating, setCreating] = useState(false);
  const list = useInfiniteQuery({
    queryKey: stockKey(entrepriseId, "movements"),
    queryFn: ({ pageParam }) => listMovements(api, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
  });
  const movements = list.data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <div className="flex flex-col gap-4">
      <ScreenHeader
        title={t("stock.movements.heading")}
        actions={canCreate ? <Button onClick={() => { setCreating(true); }}>{t("stock.movements.new")}</Button> : undefined}
      />
      <ErrorNote error={list.error} />
      {list.isSuccess && movements.length === 0 && <p className="text-texte">{t("stock.movements.empty")}</p>}
      <Table
        label={t("stock.movements.heading")}
        headers={[t("stock.number"), t("stock.date"), t("stock.type"), t("stock.item"), t("stock.warehouse"), t("stock.change"), t("stock.after"), t("stock.reason")]}
      >
        {movements.map((movement) => (
          <tr key={movement.id}>
            <td className={cell}>{movement.number}</td>
            <td className={cell}>{formatDate(movement.movement_date, i18n.language)}</td>
            <td className={cell}>{t(`stock.types.${movement.movement_type}`)}</td>
            <td className={cell}>{movement.item_code}</td>
            <td className={cell}>{movement.warehouse_code}</td>
            <td className={amountCell}>{movement.quantity_delta}</td>
            <td className={amountCell}>{movement.quantity_after}</td>
            <td className={cell}>{movement.reason}</td>
          </tr>
        ))}
      </Table>
      {list.hasNextPage && <Button variant="contour" onClick={() => { void list.fetchNextPage(); }}>{t("stock.more")}</Button>}
      {creating && <MovementDialog onClose={() => { setCreating(false); }} onPosted={() => { setCreating(false); refresh(); }} />}
    </div>
  );
}

function MovementDialog({ onClose, onPosted }: { readonly onClose: () => void; readonly onPosted: () => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const intent = useIntent();
  const { entrepriseId } = useStockAccess();
  const items = useQuery({ queryKey: stockKey(entrepriseId, "active-items"), queryFn: () => allActiveItems(api) });
  const warehouses = useQuery({ queryKey: stockKey(entrepriseId, "warehouses"), queryFn: () => listWarehouses(api) });
  const [kind, setKind] = useState<(typeof KINDS)[number]>("receipt");
  const [item, setItem] = useState("");
  const [warehouse, setWarehouse] = useState("");
  const [target, setTarget] = useState("");
  const [date, setDate] = useState(today);
  const [quantity, setQuantity] = useState("");
  const [cost, setCost] = useState("");
  const [reason, setReason] = useState("");
  const save = useMutation({
    mutationFn: async () => {
      const content = {
        kind,
        item_code: item,
        warehouse_code: warehouse,
        to_warehouse_code: kind === "transfer" ? target : null,
        movement_date: date,
        quantity: decimal(quantity),
        unit_cost: kind === "receipt" ? decimal(cost) : null,
        reason,
      };
      const { id, idempotencyKey } = intent.forPayload(content);
      const body: NewMovement = { id, ...content };
      await postMovement(api, body, idempotencyKey);
    },
    onSuccess: () => {
      intent.done();
      onPosted();
    },
  });
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    save.mutate();
  };
  const places = warehouses.data?.filter((entry) => entry.is_active) ?? [];
  const options = (
    <>
      <option value="">{t("stock.choose")}</option>
      {places.map((entry) => <option key={entry.code} value={entry.code}>{`${entry.code} - ${entry.name}`}</option>)}
    </>
  );
  return (
    <FormDialog title={t("stock.movements.new")} description={t("stock.movements.help")} onClose={onClose} busy={save.isPending}>
      <form onSubmit={submit} className="flex flex-col gap-3">
        <SelectField label={t("stock.type")} value={kind} onChange={(e) => { setKind(KINDS.find((value) => value === e.target.value) ?? "receipt"); }}>
          {KINDS.map((value) => <option key={value} value={value}>{t(`stock.kinds.${value}`)}</option>)}
        </SelectField>
        <SelectField label={t("stock.item")} value={item} required onChange={(e) => { setItem(e.target.value); }}>
          <option value="">{t("stock.choose")}</option>
          {items.data?.map((entry) => <option key={entry.code} value={entry.code}>{`${entry.code} - ${entry.name}`}</option>)}
        </SelectField>
        <SelectField label={t("stock.warehouse")} value={warehouse} required onChange={(e) => { setWarehouse(e.target.value); }}>
          {options}
        </SelectField>
        {kind === "transfer" && (
          <SelectField label={t("stock.target")} value={target} required onChange={(e) => { setTarget(e.target.value); }}>
            {options}
          </SelectField>
        )}
        <TextField label={t("stock.date")} type="date" value={date} required onChange={(e) => { setDate(e.target.value); }} />
        <TextField label={t("stock.quantity")} inputMode="decimal" value={quantity} required onChange={(e) => { setQuantity(e.target.value); }} />
        {kind === "receipt" && (
          <TextField label={t("stock.unitCost")} inputMode="decimal" value={cost} required onChange={(e) => { setCost(e.target.value); }} />
        )}
        <TextField label={t("stock.reason")} value={reason} onChange={(e) => { setReason(e.target.value); }} />
        <ErrorNote error={items.error ?? warehouses.error ?? save.error} />
        <Button type="submit" disabled={save.isPending}>{t("stock.movements.record")}</Button>
      </form>
    </FormDialog>
  );
}
