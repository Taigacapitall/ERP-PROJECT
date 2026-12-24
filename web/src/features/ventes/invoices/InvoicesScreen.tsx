import { useCallback, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { ManagedDataTable, type ExportHandler, type GridPosition, type QueryChange } from "@/components/data-table";
import { Button } from "@/components/ui/button";
import { translateError } from "@/i18n/apiErrors";

import { exportInvoices, listInvoices, type InvoiceListItem, type ListParams } from "../api";
import type { CustomerChoice } from "../components/CustomerCombobox";
import { ListEmpty, ListError } from "../components/ListStates";
import { ReadOnlyBanner } from "../components/ReadOnlyBanner";
import { ScreenHeader } from "../components/ScreenHeader";
import { useListQuery } from "../hooks/useListQuery";
import { useVentesAccess } from "../hooks/useVentesAccess";
import { DISPLAY_STATES, stateStyle, type DisplayState } from "../status";

import { Breadcrumb } from "./Breadcrumb";
import { INVOICE_FIELDS, invoiceColumns } from "./columns";
import { InvoiceFormDialog } from "./form/InvoiceFormDialog";
import { InvoiceDetail } from "./InvoiceDetail";
import { NO_BAR_FILTERS, toExportParams, type InvoiceBarFilters } from "./invoiceExport";
import { InvoiceFilters } from "./InvoiceFilters";
import { invalidateInvoiceData } from "./refresh";
import { useSummaryState } from "./useSummaryState";

const DEFAULT_SORT = [{ columnId: "invoice_date", direction: "desc" }] as const;
const EXPORT_FORMATS = ["csv", "xlsx"] as const;
const identity = (item: InvoiceListItem) => item;
const rowId = (row: InvoiceListItem) => row.id;
const rowVersion = (row: InvoiceListItem) => String(row.version);
const TABLE_ID = "ventes.invoices";
const MODE = "server";
const EMPTY_TITLE = "ventes.invoices.empty.title";
const EMPTY_BODY = "ventes.invoices.empty.body";
const NEW_REASON_ID = "invoice-new-reason";

/** Remonté à chaque changement d'entreprise : filtres, choix du client et détail ouvert repartent de zéro. */
export function InvoicesScreen() {
  const { entrepriseId } = useVentesAccess();
  return <InvoicesView key={entrepriseId} />;
}

function InvoicesView() {
  const { t } = useTranslation();
  const api = useApi();
  const access = useVentesAccess();
  const { entrepriseId, utilisateurId } = access;
  const queryClient = useQueryClient();
  const [creating, setCreating] = useState(false);

  const [filters, setFilters] = useState<InvoiceBarFilters>(NO_BAR_FILTERS);
  const [customer, setCustomer] = useState<CustomerChoice | null>(null);
  const bar = useMemo<InvoiceBarFilters>(() => ({ ...filters, customerId: customer?.id ?? "" }), [filters, customer]);
  const baseParams = useMemo<ListParams>(() => {
    const entries = [
      ["filter[status][eq]", bar.status],
      ["filter[invoice_type][eq]", bar.type],
      ["filter[currency][eq]", bar.currency],
      ["filter[invoice_date][gte]", bar.from],
      ["filter[invoice_date][lte]", bar.to],
      ["filter[customer_id][eq]", bar.customerId],
    ] as const;
    return entries.filter(([, value]) => value !== "");
  }, [bar]);
  const list = useListQuery({ resource: "invoices", fetchPage: listInvoices, toRow: identity, baseParams });
  const ids = useMemo(() => list.rows.map((row) => row.id), [list.rows]);
  const summaries = useSummaryState(ids);
  const { get: summaryOf, status: summaryStatus } = summaries;
  const balancesComplete = ids.every((id) => summaryStatus(id) === "ready");

  const [gridFiltered, setGridFiltered] = useState(false);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const [deleted, setDeleted] = useState(false);
  const [exportNotice, setExportNotice] = useState<{ readonly problem: unknown } | "inexpressible" | null>(null);

  const columns = useMemo(
    () =>
      invoiceColumns(
        {
          number: t("ventes.invoices.columns.number"),
          customer: t("ventes.invoices.columns.customer"),
          date: t("ventes.invoices.columns.date"),
          due: t("ventes.invoices.columns.due"),
          currency: t("ventes.invoices.columns.currency"),
          total: t("ventes.invoices.columns.total"),
          balance: t("ventes.invoices.columns.balance"),
          status: t("ventes.invoices.columns.status"),
          draft: t("ventes.state.draft"),
          states: Object.fromEntries(DISPLAY_STATES.map((state) => [state, t(stateStyle(state).labelKey)])) as Record<
            DisplayState,
            string
          >,
        },
        { summaries: { get: summaryOf, status: summaryStatus }, balancesComplete, onOpen: setOpenId },
      ),
    [t, summaryOf, summaryStatus, balancesComplete],
  );

  const { onQueryChange: listQueryChange, reload } = list;
  const onQueryChange = useCallback(
    (change: QueryChange) => {
      setGridFiltered(change.filters.length > 0);
      setExportNotice(null);
      listQueryChange(change);
    },
    [listQueryChange],
  );
  const onActiveCellChange = (position: GridPosition) => {
    const row = list.rows[position.row];
    if (row !== undefined) setActiveId(row.id);
  };
  const onExport = useCallback<ExportHandler>(
    async (request, signal) => {
      setExportNotice(null);
      const params = toExportParams(bar, request.filters);
      if (params === null) {
        setExportNotice("inexpressible");
        return { ok: false, code: "export_failed" };
      }
      return exportInvoices(api, request.format, params, signal, (problem) => {
        if (problem.code === "xlsx_unavailable") setExportNotice({ problem });
      });
    },
    [api, bar],
  );

  const active = list.rows.find((row) => row.id === activeId) ?? null;
  const filtered = baseParams.length > 0 || gridFiltered;
  const empty = list.ready && !list.loading && list.error === null && list.rows.length === 0 && !filtered;

  return (
    <div className="flex flex-col gap-4">
      <ReadOnlyBanner />
      <Breadcrumb current={t("ventes.invoices.title")} />
      <ScreenHeader
        title={t("ventes.invoices.listTitle")}
        actions={
          access.can("ventes.create") ? (
            <Button
              disabled={access.readOnly}
              aria-describedby={access.readOnly ? NEW_REASON_ID : undefined}
              onClick={() => {
                setDeleted(false);
                setCreating(true);
              }}
            >
              {t("ventes.invoiceForm.open")}
            </Button>
          ) : undefined
        }
      />
      {access.readOnly && access.can("ventes.create") && (
        <p id={NEW_REASON_ID} className="text-t-legende text-texte-secondaire">
          {t("ventes.readOnly.reason")}
        </p>
      )}
      <div className="flex flex-wrap items-end gap-3">
        <InvoiceFilters
          value={bar}
          customer={customer}
          onChange={(next) => {
            setExportNotice(null);
            setFilters(next);
          }}
          onCustomerChange={(next) => {
            setExportNotice(null);
            setCustomer(next);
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
      <p className="text-t-legende text-texte-secondaire">{t("ventes.invoices.totalsNote")}</p>
      <p role="status" aria-live="polite" className="text-t-corps text-titre">
        {deleted ? t("ventes.invoices.detail.deleted") : null}
      </p>
      {exportNotice !== null && (
        <p role="alert" className="text-t-corps text-titre">
          {exportNotice === "inexpressible"
            ? t("ventes.invoices.export.inexpressible")
            : translateError(exportNotice.problem, t).message}
        </p>
      )}
      {summaries.failed && (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-t-corps text-titre">
          <p>{t("ventes.invoices.summary.failed")}</p>
          <Button variant="contour" onClick={summaries.retry}>
            {t("ventes.list.retry")}
          </Button>
        </div>
      )}
      {list.error !== null && <ListError error={list.error} onRetry={reload} />}
      {empty && <ListEmpty titleKey={EMPTY_TITLE} bodyKey={EMPTY_BODY} />}
      <ManagedDataTable<InvoiceListItem>
        tableId={TABLE_ID}
        scope={{ entreprise: entrepriseId, utilisateur: utilisateurId }}
        mode={MODE}
        label={t("ventes.invoices.title")}
        columns={columns}
        serverFields={INVOICE_FIELDS}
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
        onExport={onExport}
        exportFormats={EXPORT_FORMATS}
        exportName={t("ventes.invoices.exportName")}
      />
      {creating && (
        <InvoiceFormDialog
          onClose={() => {
            setCreating(false);
          }}
          onCreated={(invoiceId) => {
            setCreating(false);
            invalidateInvoiceData(queryClient, entrepriseId);
            reload();
            setOpenId(invoiceId);
          }}
        />
      )}
      {openId !== null && (
        <InvoiceDetail
          invoiceId={openId}
          onClose={() => {
            setOpenId(null);
          }}
          onChanged={() => {
            setDeleted(false);
            reload();
          }}
          onDeleted={() => {
            setOpenId(null);
            setActiveId(null);
            setDeleted(true);
            reload();
          }}
        />
      )}
    </div>
  );
}
