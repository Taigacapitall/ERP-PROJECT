import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState, useSyncExternalStore } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { ManagedDataTable, type GridPosition, type QueryChange } from "@/components/data-table";
import { Button } from "@/components/ui/button";
import { translateError } from "@/i18n/apiErrors";

import { cancelPayment, listInvoices, listPayments, type ListParams, type PaymentListItem } from "../api";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { CustomerCombobox, type CustomerChoice } from "../components/CustomerCombobox";
import { SelectField, TextField } from "../components/fields";
import { ListEmpty, ListError } from "../components/ListStates";
import { ReadOnlyBanner } from "../components/ReadOnlyBanner";
import { ScreenHeader } from "../components/ScreenHeader";
import { useBatchedById, type FetchMany } from "../hooks/useBatchedById";
import { useCustomerNames } from "../hooks/useCustomerNames";
import { useIntent } from "../hooks/useIntent";
import { useListQuery } from "../hooks/useListQuery";
import { useVentesAccess } from "../hooks/useVentesAccess";
import { ventesKey } from "../keys";

import { PAYMENT_FIELDS, PAYMENT_METHODS, PAYMENT_STATUSES, paymentColumns } from "./columns";
import { PaymentDialog } from "./PaymentDialog";

const DEFAULT_SORT = [{ columnId: "payment_date", direction: "desc" }] as const;
const identity = (item: PaymentListItem) => item;
const rowId = (row: PaymentListItem) => row.id;

/** 12 UUID au plus : même limite de paramètre que pour les clients (C-3). */
const INVOICE_BATCH = 12;
const fetchNumbers: FetchMany<string> = async (api, ids) => {
  const page = await listInvoices(api, [
    ["filter[id][in]", ids.join(",")],
    ["limit", String(INVOICE_BATCH)],
  ]);
  return new Map(page.items.flatMap((item) => (item.number === null ? [] : [[item.id, item.number] as const])));
};

const EMPTY_FILTERS = { status: "", method: "", currency: "", from: "", to: "" };

const TABLE_ID = "ventes.payments";
const MODE = "server";
const EMPTY_TITLE = "ventes.payments.empty.title";
const EMPTY_BODY = "ventes.payments.empty.body";
const CURRENCIES = ["USD", "CDF"] as const;

export function PaymentsScreen() {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const access = useVentesAccess();
  const { entrepriseId, utilisateurId, readOnly } = access;
  const canCreate = access.can("ventes.create");
  const canAdmin = access.can("ventes.admin");
  const online = useSyncExternalStore(api.connection.subscribe, api.connection.get, () => true);
  const intent = useIntent();

  const [filters, setFilters] = useState(EMPTY_FILTERS);
  const [customer, setCustomer] = useState<CustomerChoice | null>(null);
  const customerId = customer?.id ?? "";
  const baseParams = useMemo<ListParams>(() => {
    const entries = [
      ["filter[status][eq]", filters.status],
      ["filter[method][eq]", filters.method],
      ["filter[currency][eq]", filters.currency],
      ["filter[payment_date][gte]", filters.from],
      ["filter[payment_date][lte]", filters.to],
      ["filter[customer_id][eq]", customerId],
    ] as const;
    return entries.filter(([, value]) => value !== "");
  }, [filters, customerId]);
  const list = useListQuery({ resource: "payments", fetchPage: listPayments, toRow: identity, baseParams });

  const names = useCustomerNames(list.rows.map((row) => row.customer_id));
  const numbers = useBatchedById(
    "invoice-number",
    list.rows.flatMap((row) => row.allocations.map((allocation) => allocation.invoice_id)),
    INVOICE_BATCH,
    fetchNumbers,
  );

  const [gridFiltered, setGridFiltered] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [dialog, setDialog] = useState<"create" | "cancel" | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [failure, setFailure] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const selected = list.rows.find((row) => row.id === selectedId) ?? null;

  const columns = useMemo(
    () =>
      paymentColumns({
        date: t("ventes.payments.columns.date"),
        customer: t("ventes.payments.columns.customer"),
        amount: t("ventes.payments.columns.amount"),
        method: t("ventes.payments.columns.method"),
        reference: t("ventes.payments.columns.reference"),
        status: t("ventes.payments.columns.status"),
        allocations: t("ventes.payments.columns.allocations"),
        methods: {
          CASH: t("ventes.payments.method.CASH"),
          BANK_TRANSFER: t("ventes.payments.method.BANK_TRANSFER"),
          MOBILE_MONEY: t("ventes.payments.method.MOBILE_MONEY"),
        },
        statuses: {
          RECORDED: t("ventes.payments.status.RECORDED"),
          CANCELLED: t("ventes.payments.status.CANCELLED"),
        },
        customerName: (id) => names.get(id) ?? t("ventes.payments.unknownName"),
        allocationText: (payment) =>
          payment.allocations.length === 0
            ? t("ventes.payments.noAllocation")
            : t("ventes.payments.allocationSummary", {
                total: payment.allocations.length,
                numbers: payment.allocations
                  .map((allocation) => numbers.get(allocation.invoice_id) ?? t("ventes.payments.noNumber"))
                  .join(", "),
              }),
      }),
    [t, names, numbers],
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
    if (row !== undefined) setSelectedId(row.id);
  };

  /** Après une écriture, ce qui dépend des paiements est relu. */
  const refresh = () => {
    for (const resource of ["invoice-summary", "statement", "unpaid-of-customer"]) {
      void queryClient.invalidateQueries({ queryKey: ventesKey(entrepriseId, resource) });
    }
    reload();
  };

  const cancel = async () => {
    if (selected === null) return;
    setBusy(true);
    setFailure(null);
    try {
      const args = { id: selected.id, version: selected.version };
      const result = await cancelPayment(api, { ...args, idempotencyKey: intent.forPayload(args).idempotencyKey });
      if (result.ok) {
        intent.done();
        setAnnouncement(t("ventes.payments.cancelled"));
        refresh();
      } else {
        setFailure(result.problem);
        if (result.problem.status === 412) reload();
      }
    } finally {
      setBusy(false);
      setDialog(null);
    }
  };

  const filtered = baseParams.length > 0 || gridFiltered;
  const empty = list.ready && !list.loading && list.error === null && list.rows.length === 0 && !filtered;
  const newButton = canCreate && (
    <Button
      disabled={readOnly}
      aria-describedby={readOnly ? "payments-read-only" : undefined}
      onClick={() => {
        setDialog("create");
      }}
    >
      {t("ventes.payments.new")}
    </Button>
  );
  const change = (name: keyof typeof EMPTY_FILTERS) => (event: { readonly target: { readonly value: string } }) => {
    setFilters((current) => ({ ...current, [name]: event.target.value }));
  };

  return (
    <div className="flex flex-col gap-4">
      <ReadOnlyBanner />
      <ScreenHeader title={t("ventes.payments.listTitle")} actions={newButton === false ? undefined : newButton} />
      {readOnly && (
        <p id="payments-read-only" className="text-t-legende text-texte-secondaire">
          {t("ventes.readOnly.reason")}
        </p>
      )}
      <div className="flex flex-wrap items-end gap-3">
        <SelectField label={t("ventes.payments.columns.status")} value={filters.status} onChange={change("status")}>
          <option value="">{t("ventes.payments.all")}</option>
          {PAYMENT_STATUSES.map((value) => (
            <option key={value} value={value}>
              {t(`ventes.payments.status.${value}`)}
            </option>
          ))}
        </SelectField>
        <SelectField label={t("ventes.payments.columns.method")} value={filters.method} onChange={change("method")}>
          <option value="">{t("ventes.payments.all")}</option>
          {PAYMENT_METHODS.map((value) => (
            <option key={value} value={value}>
              {t(`ventes.payments.method.${value}`)}
            </option>
          ))}
        </SelectField>
        <SelectField label={t("ventes.payments.form.currency")} value={filters.currency} onChange={change("currency")}>
          <option value="">{t("ventes.payments.all")}</option>
          {CURRENCIES.map((code) => (
            <option key={code} value={code}>
              {t(`ventes.customers.currency.${code}`)}
            </option>
          ))}
        </SelectField>
        <TextField label={t("ventes.payments.from")} type="date" value={filters.from} onChange={change("from")} />
        <TextField label={t("ventes.payments.to")} type="date" value={filters.to} onChange={change("to")} />
        <CustomerCombobox label={t("ventes.payments.columns.customer")} value={customer} onChange={setCustomer} />
        {canAdmin && (
          <Button
            variant="contour"
            disabled={selected === null || selected.status === "CANCELLED" || readOnly || !online}
            aria-describedby={readOnly ? "payments-read-only" : undefined}
            onClick={() => {
              setDialog("cancel");
            }}
          >
            {t("ventes.payments.cancel")}
          </Button>
        )}
      </div>
      <p role="status" aria-live="polite" className="text-t-corps text-titre">
        {announcement}
      </p>
      {failure !== null && (
        <p role="alert" className="text-t-corps text-titre">
          {translateError(failure, t).message}
        </p>
      )}
      {list.error !== null && <ListError error={list.error} onRetry={reload} />}
      {empty && <ListEmpty titleKey={EMPTY_TITLE} bodyKey={EMPTY_BODY} action={newButton} />}
      <ManagedDataTable<PaymentListItem>
        tableId={TABLE_ID}
        scope={{ entreprise: entrepriseId, utilisateur: utilisateurId }}
        mode={MODE}
        label={t("ventes.payments.title")}
        columns={columns}
        serverFields={PAYMENT_FIELDS}
        defaultSort={DEFAULT_SORT}
        rows={list.rows}
        getRowId={rowId}
        loading={list.loading}
        hasMore={list.hasMore}
        cursor={list.cursor}
        onLoadMore={list.loadMore}
        onQueryChange={onQueryChange}
        onActiveCellChange={onActiveCellChange}
      />
      {dialog === "create" && (
        <PaymentDialog
          onClose={() => {
            setDialog(null);
          }}
          onRecorded={() => {
            setDialog(null);
            setAnnouncement(t("ventes.payments.recorded"));
            refresh();
          }}
        />
      )}
      <ConfirmDialog
        open={dialog === "cancel" && selected !== null}
        title={t("ventes.payments.cancel")}
        description={t("ventes.payments.confirmCancel")}
        confirmLabel={t("ventes.confirm.confirm")}
        busy={busy}
        onConfirm={() => {
          void cancel();
        }}
        onCancel={() => {
          setDialog(null);
        }}
      />
    </div>
  );
}
