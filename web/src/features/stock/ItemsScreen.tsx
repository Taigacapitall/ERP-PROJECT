import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { ErrorNote, Table } from "@/features/accounting/shared";
import { SelectField, TextField } from "@/features/ventes/components/fields";
import { FormDialog } from "@/features/ventes/components/FormDialog";
import { ScreenHeader } from "@/features/ventes/components/ScreenHeader";

import { createItem, createWarehouse, listItems, listWarehouses, setItemActive, setWarehouseActive, updateItem, type Item } from "./api";
import { amountCell, cell, decimal, stockKey, useRefresh, useStockAccess } from "./hooks";

const CURRENCIES = ["USD", "CDF"] as const;

export function ItemsScreen() {
  const { entrepriseId } = useStockAccess();
  return (
    <div key={entrepriseId} className="flex flex-col gap-8">
      <Items />
      <Warehouses />
    </div>
  );
}

function Items() {
  const { t } = useTranslation();
  const api = useApi();
  const refresh = useRefresh();
  const { entrepriseId, canCreate, canAdmin } = useStockAccess();
  const [dialog, setDialog] = useState<{ readonly item: Item | null } | null>(null);
  const list = useInfiniteQuery({
    queryKey: stockKey(entrepriseId, "items"),
    queryFn: ({ pageParam }) => listItems(api, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
  });
  const items = list.data?.pages.flatMap((page) => page.items) ?? [];
  const toggle = useMutation({ mutationFn: (item: Item) => setItemActive(api, item.code, !item.is_active), onSuccess: refresh });

  return (
    <section className="flex flex-col gap-3">
      <ScreenHeader
        title={t("stock.items.heading")}
        actions={canCreate ? <Button onClick={() => { setDialog({ item: null }); }}>{t("stock.items.new")}</Button> : undefined}
      />
      <ErrorNote error={list.error ?? toggle.error} />
      {list.isSuccess && items.length === 0 && <p className="text-texte">{t("stock.items.empty")}</p>}
      <Table
        label={t("stock.items.heading")}
        headers={[t("stock.code"), t("stock.name"), t("stock.onHand"), t("stock.unit"), t("stock.threshold"), t("stock.state"), t("stock.actions")]}
      >
        {items.map((item) => (
          <tr key={item.code}>
            <td className={cell}>{item.code}</td>
            <td className={cell}>
              {item.name}
              <ul className="text-t-legende">
                {item.levels.map((level) => (
                  <li key={level.warehouse_code}>{t("stock.items.level", { warehouse: level.warehouse_code, quantity: level.quantity })}</li>
                ))}
              </ul>
            </td>
            <td className={amountCell}>{item.on_hand}</td>
            <td className={cell}>{item.unit}</td>
            <td className={amountCell}>{item.reorder_threshold}</td>
            <td className={cell}>{t(item.is_active ? "stock.active" : "stock.inactive")}</td>
            <td className={cell}>
              <div className="flex flex-wrap gap-2">
                {canCreate && <Button variant="contour" onClick={() => { setDialog({ item }); }}>{t("stock.edit")}</Button>}
                {canAdmin && (
                  <Button variant="contour" disabled={toggle.isPending} onClick={() => { toggle.mutate(item); }}>
                    {t(item.is_active ? "stock.deactivate" : "stock.reactivate")}
                  </Button>
                )}
              </div>
            </td>
          </tr>
        ))}
      </Table>
      {list.hasNextPage && <Button variant="contour" onClick={() => { void list.fetchNextPage(); }}>{t("stock.more")}</Button>}
      {dialog !== null && (
        <ItemDialog item={dialog.item} onClose={() => { setDialog(null); }} onSaved={() => { setDialog(null); refresh(); }} />
      )}
    </section>
  );
}

function ItemDialog({ item, onClose, onSaved }: { readonly item: Item | null; readonly onClose: () => void; readonly onSaved: () => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const [code, setCode] = useState(item?.code ?? "");
  const [name, setName] = useState(item?.name ?? "");
  const [unit, setUnit] = useState("");
  const [currency, setCurrency] = useState<"USD" | "CDF">("USD");
  const [threshold, setThreshold] = useState(item?.reorder_threshold ?? "");
  const save = useMutation({
    mutationFn: async () => {
      const reorder_threshold = threshold.trim() === "" ? null : decimal(threshold);
      if (item !== null) await updateItem(api, { code: item.code, name, reorder_threshold });
      else await createItem(api, { code, name, currency, category: "", reorder_threshold, ...(unit.trim() === "" ? {} : { unit }) });
    },
    onSuccess: onSaved,
  });
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    save.mutate();
  };
  return (
    <FormDialog title={t(item === null ? "stock.items.new" : "stock.items.edit")} description={t("stock.items.help")} onClose={onClose} busy={save.isPending}>
      <form onSubmit={submit} className="flex flex-col gap-3">
        {item === null && <TextField label={t("stock.code")} value={code} required onChange={(e) => { setCode(e.target.value); }} />}
        <TextField label={t("stock.name")} value={name} required onChange={(e) => { setName(e.target.value); }} />
        {item === null && (
          <>
            <TextField label={t("stock.unit")} value={unit} onChange={(e) => { setUnit(e.target.value); }} />
            <SelectField label={t("stock.currency")} value={currency} onChange={(e) => { setCurrency(e.target.value === "CDF" ? "CDF" : "USD"); }}>
              {CURRENCIES.map((value) => <option key={value} value={value}>{value}</option>)}
            </SelectField>
          </>
        )}
        <TextField label={t("stock.threshold")} inputMode="decimal" value={threshold} onChange={(e) => { setThreshold(e.target.value); }} />
        <ErrorNote error={save.error} />
        <Button type="submit" disabled={save.isPending}>{t("stock.save")}</Button>
      </form>
    </FormDialog>
  );
}

function Warehouses() {
  const { t } = useTranslation();
  const api = useApi();
  const refresh = useRefresh();
  const { entrepriseId, canAdmin } = useStockAccess();
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const list = useQuery({ queryKey: stockKey(entrepriseId, "warehouses"), queryFn: () => listWarehouses(api) });
  const act = useMutation({
    mutationFn: (action: { readonly code: string; readonly name?: string; readonly active: boolean }) =>
      action.name === undefined ? setWarehouseActive(api, action.code, action.active) : createWarehouse(api, action.code, action.name),
    onSuccess: (_data, action) => {
      if (action.name !== undefined) {
        setCode("");
        setName("");
      }
      refresh();
    },
  });
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    act.mutate({ code, name, active: true });
  };
  return (
    <section className="flex flex-col gap-3">
      <ScreenHeader title={t("stock.warehouses.heading")} />
      <ErrorNote error={list.error ?? act.error} />
      <Table label={t("stock.warehouses.heading")} headers={[t("stock.code"), t("stock.name"), t("stock.state"), t("stock.actions")]}>
        {list.data?.map((warehouse) => (
          <tr key={warehouse.code}>
            <td className={cell}>{warehouse.code}</td>
            <td className={cell}>{warehouse.name}</td>
            <td className={cell}>{t(warehouse.is_active ? "stock.active" : "stock.inactive")}</td>
            <td className={cell}>
              {canAdmin && (
                <Button variant="contour" disabled={act.isPending} onClick={() => { act.mutate({ code: warehouse.code, active: !warehouse.is_active }); }}>
                  {t(warehouse.is_active ? "stock.deactivate" : "stock.reactivate")}
                </Button>
              )}
            </td>
          </tr>
        ))}
      </Table>
      {canAdmin && (
        <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
          <TextField label={t("stock.warehouses.code")} value={code} required onChange={(e) => { setCode(e.target.value); }} />
          <TextField label={t("stock.warehouses.name")} value={name} required onChange={(e) => { setName(e.target.value); }} />
          <Button type="submit" disabled={act.isPending}>{t("stock.warehouses.add")}</Button>
        </form>
      )}
    </section>
  );
}
