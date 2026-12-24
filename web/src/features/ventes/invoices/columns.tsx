import type { ManagedColumn, ManagedDataTableProps } from "@/components/data-table";

import type { Invoice, InvoiceListItem } from "../api";
import { StatusPill } from "../components/StatusPill";
import type { DisplayState } from "../status";

import { SummaryPending } from "./SummaryPending";
import type { SummaryState } from "./useSummaryState";

// Clés d'objet plutôt que chaînes (`hardcoded.test`) ; `satisfies` impose la liste complète du contrat.
const STATUSES = { DRAFT: 0, VALIDATED: 0, CERTIFIED: 0, REJECTED: 0 } satisfies Record<Invoice["status"], 0>;
const TYPES = { vente: 0, avoir: 0 } satisfies Record<Invoice["invoice_type"], 0>;
export const INVOICE_STATUSES = Object.keys(STATUSES) as (keyof typeof STATUSES)[];
export const INVOICE_TYPES = Object.keys(TYPES) as (keyof typeof TYPES)[];
export const CURRENCIES = ["USD", "CDF"] as const;

const RANGE = ["gt", "gte", "lt", "lte"] as const;

export const INVOICE_FIELDS: NonNullable<ManagedDataTableProps<InvoiceListItem>["serverFields"]> = [
  { name: "id", kind: "id", ops: ["eq", "in"], sortable: true },
  { name: "number", kind: "string", ops: ["contains"], sortable: false },
  { name: "customer_id", kind: "id", ops: ["eq", "in"], sortable: false },
  { name: "status", kind: "enum", ops: ["eq", "in"], sortable: false, choices: INVOICE_STATUSES },
  { name: "invoice_type", kind: "enum", ops: ["eq", "in"], sortable: false, choices: INVOICE_TYPES },
  { name: "currency", kind: "enum", ops: ["eq", "in"], sortable: false, choices: CURRENCIES },
  { name: "invoice_date", kind: "date", ops: RANGE, sortable: true },
  { name: "due_date", kind: "date", ops: RANGE, sortable: true },
  { name: "updated_at", kind: "datetime", ops: RANGE, sortable: true },
];

export interface InvoiceText {
  readonly number: string;
  readonly customer: string;
  readonly date: string;
  readonly due: string;
  readonly currency: string;
  readonly total: string;
  readonly balance: string;
  readonly status: string;
  readonly draft: string;
  readonly states: Readonly<Record<DisplayState, string>>;
}

export interface InvoiceColumnContext {
  readonly summaries: Pick<SummaryState, "get" | "status">;
  /** Vrai quand chaque ligne chargée a son résumé : sinon le total des soldes serait partiel, il n'est pas affiché. */
  readonly balancesComplete: boolean;
  readonly onOpen: (id: string) => void;
}

/** Client, solde et état viennent des résumés du serveur (C-1, C-2). Montants ni triables ni filtrables (C-4). */
export function invoiceColumns(text: InvoiceText, context: InvoiceColumnContext): readonly ManagedColumn<InvoiceListItem>[] {
  const { summaries, balancesComplete, onOpen } = context;
  const pending = (id: string) => {
    const status = summaries.status(id);
    return status === "ready" ? null : <SummaryPending status={status} />;
  };
  return [
    {
      id: "number",
      header: text.number,
      type: "text",
      accessor: (row) => row.number ?? text.draft,
      hideable: false,
      // Hors de l'ordre de tabulation : au clavier, le bouton « Ouvrir » agit sur la ligne active (E4b A-02).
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
    {
      id: "customer_id",
      header: text.customer,
      type: "text",
      accessor: (row) => summaries.get(row.id)?.customer_name,
      filterable: false,
      width: 220,
      cell: ({ row, text: label }) => pending(row.id) ?? label,
    },
    { id: "invoice_date", header: text.date, type: "date", accessor: (row) => row.invoice_date, filterable: false },
    { id: "due_date", header: text.due, type: "date", accessor: (row) => row.due_date, filterable: false },
    { id: "currency", header: text.currency, type: "text", accessor: (row) => row.currency, filterable: false, width: 80 },
    {
      id: "total_ttc",
      header: text.total,
      type: "amount",
      accessor: (row) => row.total_ttc?.amount,
      currency: (row) => row.currency,
      totalizable: true,
      filterable: false,
    },
    {
      id: "net_due",
      header: text.balance,
      type: "amount",
      accessor: (row) => summaries.get(row.id)?.net_due.amount,
      currency: (row) => row.currency,
      totalizable: balancesComplete,
      filterable: false,
      cell: ({ row, text: label }) => pending(row.id) ?? label,
    },
    {
      id: "status",
      header: text.status,
      type: "text",
      // Libellé : c'est aussi ce qu'écrit le CSV des lignes chargées.
      accessor: (row) => {
        const state = summaries.get(row.id)?.display_state;
        return state === undefined ? undefined : text.states[state];
      },
      filterable: false,
      cell: ({ row }) => {
        const summary = summaries.get(row.id);
        return summary === undefined ? pending(row.id) : <StatusPill state={summary.display_state} />;
      },
    },
  ];
}
