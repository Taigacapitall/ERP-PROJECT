import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { ManagedDataTable, type GridPosition, type QueryChange } from "@/components/data-table";
import { Button } from "@/components/ui/button";

import { listUnpaid, type ListParams, type UnpaidItem } from "../api";
import { TextField } from "../components/fields";
import { ListEmpty, ListError } from "../components/ListStates";
import { ReadOnlyBanner } from "../components/ReadOnlyBanner";
import { ScreenHeader } from "../components/ScreenHeader";
import { useListQuery } from "../hooks/useListQuery";
import { useVentesAccess } from "../hooks/useVentesAccess";
import { Breadcrumb } from "../invoices/Breadcrumb";
import { InvoiceDetail } from "../invoices/InvoiceDetail";

import { UNPAID_FIELDS, unpaidColumns } from "./columns";

const DEFAULT_SORT = [{ columnId: "due_date", direction: "asc" }] as const;
const identity = (item: UnpaidItem) => item;
const rowId = (row: UnpaidItem) => row.id;
const rowVersion = (row: UnpaidItem) => String(row.version);
const TABLE_ID = "ventes.unpaid";
const MODE = "server";
const EMPTY_TITLE = "ventes.unpaid.empty.title";
const EMPTY_BODY = "ventes.unpaid.empty.body";

export function UnpaidScreen() {
  const { entrepriseId } = useVentesAccess();
  return <UnpaidView key={entrepriseId} />;
}

function UnpaidView() {
  const { t } = useTranslation();
  const { entrepriseId, utilisateurId } = useVentesAccess();
  const [overdue, setOverdue] = useState(false);
  const [asOf, setAsOf] = useState("");
  const baseParams = useMemo<ListParams>(
    () => [
      ...(overdue ? [["filter[overdue][eq]", String(overdue)] as const] : []),
      ...(asOf === "" ? [] : [["filter[as_of][eq]", asOf] as const]),
    ],
    [overdue, asOf],
  );
  const list = useListQuery({ resource: "unpaid", fetchPage: listUnpaid, toRow: identity, baseParams });

  const [gridFiltered, setGridFiltered] = useState(false);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const columns = useMemo(
    () =>
      unpaidColumns(
        {
          number: t("ventes.unpaid.columns.number"),
          customer: t("ventes.unpaid.columns.customer"),
          due: t("ventes.unpaid.columns.due"),
          days: t("ventes.unpaid.columns.days"),
          total: t("ventes.unpaid.columns.total"),
          paid: t("ventes.unpaid.columns.paid"),
          balance: t("ventes.unpaid.columns.balance"),
        },
        setOpenId,
      ),
    [t],
  );

  const { onQueryChange: listQueryChange, reload } = list;
  const onQueryChange = useCallback(
    (change: QueryChange) => {
      setGridFiltered(change.filters.length > 0);
      listQueryChange(change);
    },
    [listQueryChange],
  );
  const onActiveCellChange = (position: GridPosition) => {
    const row = list.rows[position.row];
    if (row !== undefined) setActiveId(row.id);
  };
  const active = list.rows.find((row) => row.id === activeId) ?? null;
  const filtered = baseParams.length > 0 || gridFiltered;
  const empty = list.ready && !list.loading && list.error === null && list.rows.length === 0 && !filtered;

  return (
    <div className="flex flex-col gap-4">
      <ReadOnlyBanner />
      <Breadcrumb current={t("ventes.unpaid.title")} />
      <ScreenHeader title={t("ventes.unpaid.listTitle")} />
      <div className="flex flex-wrap items-end gap-3">
        <Button
          variant={overdue ? "plein" : "contour"}
          aria-pressed={overdue}
          onClick={() => {
            setOverdue((current) => !current);
          }}
        >
          {t("ventes.unpaid.overdueOnly")}
        </Button>
        <TextField
          label={t("ventes.unpaid.asOf")}
          type="date"
          value={asOf}
          onChange={(event) => {
            setAsOf(event.target.value);
          }}
        />
        <Button
          variant="contour"
          disabled={active === null}
          onClick={() => {
            setOpenId(activeId);
          }}
        >
          {t("ventes.invoices.open")}
        </Button>
      </div>
      {list.error !== null && <ListError error={list.error} onRetry={reload} />}
      {empty && <ListEmpty titleKey={EMPTY_TITLE} bodyKey={EMPTY_BODY} />}
      <ManagedDataTable<UnpaidItem>
        tableId={TABLE_ID}
        scope={{ entreprise: entrepriseId, utilisateur: utilisateurId }}
        mode={MODE}
        label={t("ventes.unpaid.title")}
        columns={columns}
        serverFields={UNPAID_FIELDS}
        defaultSort={DEFAULT_SORT}
        rows={list.rows}
        getRowId={rowId}
        getRowVersion={rowVersion}
        loading={list.loading}
        hasMore={list.hasMore}
        cursor={list.cursor}
        onLoadMore={list.loadMore}
        onQueryChange={onQueryChange}
        onActiveCellChange={onActiveCellChange}
        exportName={t("ventes.unpaid.exportName")}
      />
      {openId !== null && (
        <InvoiceDetail
          invoiceId={openId}
          onClose={() => {
            setOpenId(null);
          }}
          onChanged={reload}
          onDeleted={() => {
            setOpenId(null);
            reload();
          }}
        />
      )}
    </div>
  );
}
