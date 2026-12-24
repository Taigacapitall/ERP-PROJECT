import type { ManagedColumn, ManagedDataTableProps } from "@/components/data-table";

import type { UnpaidItem } from "../api";

const RANGE = ["gt", "gte", "lt", "lte"] as const;
// Clés d'objet plutôt que chaînes (`hardcoded.test`).
const UNPAID_STATUSES = { VALIDATED: 0, CERTIFIED: 0 } satisfies Partial<Record<UnpaidItem["invoice"]["status"], 0>>;

export const UNPAID_FIELDS: NonNullable<ManagedDataTableProps<UnpaidItem>["serverFields"]> = [
  { name: "id", kind: "id", ops: ["eq", "in"], sortable: true },
  { name: "number", kind: "string", ops: ["contains"], sortable: false },
  { name: "customer_id", kind: "id", ops: ["eq", "in"], sortable: false },
  { name: "status", kind: "enum", ops: ["eq", "in"], sortable: false, choices: Object.keys(UNPAID_STATUSES) },
  { name: "currency", kind: "enum", ops: ["eq", "in"], sortable: false, choices: ["USD", "CDF"] },
  { name: "invoice_date", kind: "date", ops: RANGE, sortable: true },
  { name: "due_date", kind: "date", ops: RANGE, sortable: true },
  { name: "as_of", kind: "date", ops: ["eq"], sortable: false },
  { name: "overdue", kind: "bool", ops: ["eq"], sortable: false },
];

export interface UnpaidText {
  readonly number: string;
  readonly customer: string;
  readonly due: string;
  readonly days: string;
  readonly total: string;
  readonly paid: string;
  readonly balance: string;
}

/** Tout vient de `GET /unpaid-invoices` : aucun résumé, aucun calcul. */
export function unpaidColumns(text: UnpaidText, onOpen: (id: string) => void): readonly ManagedColumn<UnpaidItem>[] {
  return [
    {
      id: "number",
      header: text.number,
      type: "text",
      accessor: (row) => row.invoice.number,
      hideable: false,
      cell: ({ row, text: label }) => (
        <button
          type="button"
          tabIndex={-1}
          className="cursor-pointer underline"
          onClick={() => {
            onOpen(row.id);
          }}
        >
          {label}
        </button>
      ),
    },
    { id: "customer_name", header: text.customer, type: "text", accessor: (row) => row.customer_name, filterable: false, width: 220 },
    { id: "due_date", header: text.due, type: "date", accessor: (row) => row.invoice.due_date, filterable: false },
    { id: "days_overdue", header: text.days, type: "text", accessor: (row) => String(row.days_overdue), filterable: false },
    {
      id: "total",
      header: text.total,
      type: "amount",
      accessor: (row) => row.invoice.total_ttc?.amount,
      currency: (row) => row.invoice.currency,
      totalizable: true,
      filterable: false,
    },
    {
      id: "paid",
      header: text.paid,
      type: "amount",
      accessor: (row) => row.paid.amount,
      currency: (row) => row.paid.currency,
      totalizable: true,
      filterable: false,
    },
    {
      id: "net_due",
      header: text.balance,
      type: "amount",
      accessor: (row) => row.net_due.amount,
      currency: (row) => row.net_due.currency,
      totalizable: true,
      filterable: false,
    },
  ];
}
