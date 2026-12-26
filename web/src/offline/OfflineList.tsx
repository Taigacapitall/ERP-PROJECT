import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import type { CacheState, ListName } from "@vorpal/offline-core";

import { ManagedDataTable, type ManagedColumn } from "@/components/data-table";
import { Button } from "@/components/ui/button";
import type { InvoiceSummary, PaymentListItem } from "@/features/ventes/api";
import { ScreenHeader } from "@/features/ventes/components/ScreenHeader";
import { customerColumns } from "@/features/ventes/customers/columns";
import { CustomerDialog } from "@/features/ventes/customers/CustomerDialog";
import { InvoiceFormDialog } from "@/features/ventes/invoices/form/InvoiceFormDialog";
import { PaymentDialog } from "@/features/ventes/payments/PaymentDialog";
import { useVentesAccess, type VentesPermission } from "@/features/ventes/hooks/useVentesAccess";
import { invoiceColumns } from "@/features/ventes/invoices/columns";
import { paymentColumns } from "@/features/ventes/payments/columns";
import { DISPLAY_STATES, stateStyle, type DisplayState } from "@/features/ventes/status";
import { unpaidColumns } from "@/features/ventes/unpaid/columns";
import { formatDateTime } from "@/lib/format";

import { useCacheState } from "./context";
import { useQueueService } from "./queue/context";
import { cachedItems, type ListItems } from "./rows";

const REASON_ID = "offline-reason";
const PREFIX = "offline.";
const MODE = "local";

type ActionKey = "create" | "open" | "toggle" | "cancel";

/** Actions de chaque écran : toutes désactivées hors ligne, avec la raison. */
const ACTIONS: Readonly<Record<ListName, readonly (readonly [ActionKey, VentesPermission])[]>> = {
  customers: [["create", "ventes.create"], ["open", "ventes.view"], ["toggle", "ventes.admin"]],
  invoices: [["create", "ventes.create"], ["open", "ventes.view"]],
  payments: [["create", "ventes.create"], ["cancel", "ventes.admin"]],
  unpaid: [["open", "ventes.view"]],
};

/** Hors ligne : ni ouverture de détail, ni édition ; tri et filtres sur les lignes en cache. */
function localColumns<Row>(columns: readonly ManagedColumn<Row>[], plain: readonly string[] = []): readonly ManagedColumn<Row>[] {
  return columns.map((column) => {
    const { cell, ...rest } = column;
    const keep = cell !== undefined && !plain.includes(column.id);
    return { ...rest, ...(keep ? { cell } : {}), editable: false, filterable: true };
  });
}

interface TableProps<Row> {
  readonly name: ListName;
  readonly columns: readonly ManagedColumn<Row>[];
  readonly rows: readonly Row[];
  readonly getRowId: (row: Row) => string;
  readonly label: string;
}

function Table<Row>({ name, columns, rows, getRowId, label }: TableProps<Row>) {
  const { t } = useTranslation();
  return (
    <ManagedDataTable<Row>
      tableId={`${PREFIX}${name}`}
      scope={null}
      mode={MODE}
      label={label}
      columns={columns}
      rows={rows}
      getRowId={getRowId}
      exportName={t("offline.exportName", { name: t(`ventes.${name}.title`) })}
    />
  );
}

function CustomersTable({ items }: { readonly items: readonly ListItems["customers"][] }) {
  const { t } = useTranslation();
  const columns = useMemo(
    () =>
      localColumns(
        customerColumns(
          {
            name: t("ventes.customers.columns.name"),
            nif: t("ventes.customers.columns.nif"),
            rccm: t("ventes.customers.columns.rccm"),
            address: t("ventes.customers.columns.address"),
            currency: t("ventes.customers.columns.currency"),
            terms: t("ventes.customers.columns.terms"),
            active: t("ventes.customers.columns.active"),
            termsText: (label, days) => t("ventes.customers.terms", { label, days }),
            activeText: t("ventes.state.active"),
            inactiveText: t("ventes.state.inactive"),
            createdMark: t("ventes.customers.createdMark"),
          },
          null,
        ),
      ),
    [t],
  );
  return <Table name="customers" label={t("ventes.customers.title")} columns={columns} rows={items} getRowId={(row) => row.partner.id} />;
}

function InvoicesTable({ items, state }: { readonly items: readonly ListItems["invoices"][]; readonly state: CacheState }) {
  const { t } = useTranslation();
  const summaries = state.refs.summaries as Readonly<Record<string, InvoiceSummary>>;
  const columns = useMemo(
    () =>
      localColumns(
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
            states: Object.fromEntries(DISPLAY_STATES.map((value) => [value, t(stateStyle(value).labelKey)])) as Record<DisplayState, string>,
          },
          {
            // Un résumé absent reste vide : jamais un zéro (H-7).
            summaries: { get: (id) => summaries[id], status: () => "ready" },
            balancesComplete: items.every((item) => summaries[item.id] !== undefined),
            onOpen: () => undefined,
          },
        ),
        ["number", "customer_id", "net_due"],
      ),
    [t, summaries, items],
  );
  return <Table name="invoices" label={t("ventes.invoices.title")} columns={columns} rows={items} getRowId={(row) => row.id} />;
}

function PaymentsTable({ items, state }: { readonly items: readonly PaymentListItem[]; readonly state: CacheState }) {
  const { t } = useTranslation();
  const columns = useMemo(() => {
    const names = new Map<string, string>(Object.entries(state.refs.customerNames) as [string, string][]);
    for (const item of cachedItems("customers", state.lists.customers?.rows ?? [])) names.set(item.partner.id, item.partner.name);
    const numbers = new Map<string, string>(Object.entries(state.refs.invoiceNumbers) as [string, string][]);
    for (const item of cachedItems("invoices", state.lists.invoices?.rows ?? [])) {
      if (item.number !== null) numbers.set(item.id, item.number);
    }
    return localColumns(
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
        statuses: { RECORDED: t("ventes.payments.status.RECORDED"), CANCELLED: t("ventes.payments.status.CANCELLED") },
        customerName: (id) => names.get(id) ?? t("ventes.payments.unknownName"),
        allocationText: (payment) =>
          payment.allocations.length === 0
            ? t("ventes.payments.noAllocation")
            : t("ventes.payments.allocationSummary", {
                total: payment.allocations.length,
                numbers: payment.allocations.map((item) => numbers.get(item.invoice_id) ?? t("ventes.payments.noNumber")).join(", "),
              }),
      }),
    );
  }, [t, state]);
  return <Table name="payments" label={t("ventes.payments.title")} columns={columns} rows={items} getRowId={(row) => row.id} />;
}

function UnpaidTable({ items }: { readonly items: readonly ListItems["unpaid"][] }) {
  const { t } = useTranslation();
  const columns = useMemo(
    () =>
      localColumns(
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
          () => undefined,
        ),
        ["number"],
      ),
    [t],
  );
  return <Table name="unpaid" label={t("ventes.unpaid.title")} columns={columns} rows={items} getRowId={(row) => row.id} />;
}

export function OfflineList({ name: list }: { readonly name: ListName }) {
  const { t, i18n } = useTranslation();
  const { can, entrepriseId } = useVentesAccess();
  const state = useCacheState();
  const queue = useQueueService();
  const [creating, setCreating] = useState(false);
  const closeForm = () => {
    setCreating(false);
  };
  if (state === undefined) return <p role="status">{t("ventes.list.loading")}</p>;
  const mine = state !== null && state.scope.companyId === entrepriseId ? state : null;
  const cached = mine?.lists[list];
  const actions = ACTIONS[list].filter(([, permission]) => can(permission));
  return (
    <div className="flex flex-col gap-4">
      <ScreenHeader
        title={t(`ventes.${list}.listTitle`)}
        actions={actions.map(([key]) => {
          const allowed = key === "create" && queue !== null;
          return (
            <Button
              key={key}
              variant="contour"
              disabled={!allowed}
              aria-describedby={allowed ? undefined : REASON_ID}
              onClick={() => {
                setCreating(true);
              }}
            >
              {t(`offline.actions.${list}.${key}` as "offline.actions.customers.create")}
            </Button>
          );
        })}
      />
      {creating && list === "customers" && <CustomerDialog onClose={closeForm} onCreated={closeForm} />}
      {creating && list === "payments" && <PaymentDialog onClose={closeForm} onRecorded={closeForm} />}
      {creating && list === "invoices" && <InvoiceFormDialog onClose={closeForm} onCreated={closeForm} />}
      <p id={REASON_ID} className="text-t-legende text-texte-secondaire">
        {t("offline.reason")}
      </p>
      {mine === null || cached === undefined ? (
        <p role="status" className="text-t-corps text-titre">
          {t("offline.never")}
        </p>
      ) : (
        <>
          <p role="status" className="text-t-corps text-titre">
            {t("offline.count", { total: cached.rows.length })}
            {" · "}
            {t("offline.updated", { date: formatDateTime(new Date(cached.updatedAt).toISOString(), i18n.language) })}
          </p>
          <p className="text-t-legende text-texte-secondaire">{t("offline.scope")}</p>
          {list === "unpaid" && <p className="text-t-legende text-texte-secondaire">{t("offline.overdueAsOf")}</p>}
          {list === "customers" && <CustomersTable items={cachedItems("customers", cached.rows)} />}
          {list === "invoices" && <InvoicesTable items={cachedItems("invoices", cached.rows)} state={mine} />}
          {list === "payments" && <PaymentsTable items={cachedItems("payments", cached.rows)} state={mine} />}
          {list === "unpaid" && <UnpaidTable items={cachedItems("unpaid", cached.rows)} />}
        </>
      )}
    </div>
  );
}
