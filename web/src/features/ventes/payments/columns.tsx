import type { ManagedColumn, ManagedDataTableProps } from "@/components/data-table";

import type { PaymentListItem } from "../api";

// Clés d'objet plutôt que chaînes (`hardcoded.test`) ; `satisfies` impose la liste complète du contrat.
const METHODS = { CASH: 0, BANK_TRANSFER: 0, MOBILE_MONEY: 0 } satisfies Record<PaymentListItem["method"], 0>;
const STATUSES = { RECORDED: 0, CANCELLED: 0 } satisfies Record<PaymentListItem["status"], 0>;
type NonEmpty<T> = [T, ...T[]];
export const PAYMENT_METHODS = Object.keys(METHODS) as NonEmpty<keyof typeof METHODS>;
export const PAYMENT_STATUSES = Object.keys(STATUSES) as NonEmpty<keyof typeof STATUSES>;

const RANGE = ["gt", "gte", "lt", "lte"] as const;

export const PAYMENT_FIELDS: NonNullable<ManagedDataTableProps<PaymentListItem>["serverFields"]> = [
  { name: "id", kind: "id", ops: ["eq", "in"], sortable: true },
  { name: "customer_id", kind: "id", ops: ["eq", "in"], sortable: false },
  { name: "method", kind: "enum", ops: ["eq", "in"], sortable: false, choices: PAYMENT_METHODS },
  { name: "status", kind: "enum", ops: ["eq", "in"], sortable: false, choices: PAYMENT_STATUSES },
  { name: "currency", kind: "enum", ops: ["eq", "in"], sortable: false, choices: ["USD", "CDF"] },
  { name: "reference", kind: "string", ops: ["contains"], sortable: false },
  { name: "payment_date", kind: "date", ops: RANGE, sortable: true },
  { name: "updated_at", kind: "datetime", ops: RANGE, sortable: true },
];

export interface PaymentText {
  readonly date: string;
  readonly customer: string;
  readonly amount: string;
  readonly method: string;
  readonly reference: string;
  readonly status: string;
  readonly allocations: string;
  readonly methods: Readonly<Record<PaymentListItem["method"], string>>;
  readonly statuses: Readonly<Record<PaymentListItem["status"], string>>;
  readonly customerName: (id: string) => string;
  readonly allocationText: (payment: PaymentListItem) => string;
}

/** Lecture seule (C-6). Période, client, mode, statut et devise se filtrent dans la barre d'actions. */
export function paymentColumns(text: PaymentText): readonly ManagedColumn<PaymentListItem>[] {
  return [
    { id: "payment_date", header: text.date, type: "date", accessor: (row) => row.payment_date, filterable: false },
    {
      id: "customer_id",
      header: text.customer,
      type: "text",
      accessor: (row) => text.customerName(row.customer_id),
      filterable: false,
      hideable: false,
      width: 220,
    },
    {
      id: "amount",
      header: text.amount,
      type: "amount",
      accessor: (row) => row.amount.amount,
      currency: (row) => row.amount.currency,
    },
    {
      id: "method",
      header: text.method,
      type: "enum",
      accessor: (row) => row.method,
      options: PAYMENT_METHODS.map((value) => ({ value, label: text.methods[value] })),
      filterable: false,
    },
    { id: "reference", header: text.reference, type: "text", accessor: (row) => row.reference },
    {
      id: "status",
      header: text.status,
      type: "enum",
      accessor: (row) => row.status,
      options: PAYMENT_STATUSES.map((value) => ({ value, label: text.statuses[value] })),
      filterable: false,
      cell: ({ row, text: label }) => (
        <span
          className={
            row.status === "RECORDED"
              ? "rounded-pilule border border-titre px-3 text-t-legende font-semibold"
              : "rounded-pilule border border-dashed border-titre px-3 text-t-legende font-semibold"
          }
        >
          {label}
        </span>
      ),
    },
    { id: "allocations", header: text.allocations, type: "text", accessor: (row) => text.allocationText(row), width: 240 },
  ];
}
