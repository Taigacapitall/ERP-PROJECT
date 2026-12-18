import type { ColumnDef, ServerField } from "@/components/data-table/core";
import type { GridColumn } from "@/components/data-table/grid/types";

export interface Invoice {
  readonly id: string;
  readonly number: string;
  readonly customer: string;
  readonly status: "draft" | "issued" | "paid";
  readonly date: string;
  readonly due: string | null;
  readonly total: string;
  readonly balance: string;
  readonly currency: string;
}

export const STATUS_OPTIONS = [
  { value: "draft", label: "Brouillon" },
  { value: "issued", label: "Émise" },
  { value: "paid", label: "Payée" },
] as const;

const row = (
  n: number,
  customer: string,
  status: Invoice["status"],
  date: string,
  due: string | null,
  total: string,
  balance: string,
  currency: string,
): Invoice => ({ id: `inv-${String(n)}`, number: `F-00${String(n)}`, customer, status, date, due, total, balance, currency });

/** Six lignes aux valeurs connues : USD 100,00 + 250,50 + 1200,25 + 10,00 = 1560,75 ; CDF 75000 + 30000 = 105000. */
export const SMALL: readonly Invoice[] = [
  row(1, "Alpha", "issued", "2026-03-10", "2026-04-10", "100.00", "100.00", "USD"),
  row(2, "Bravo", "paid", "2026-01-05", "2026-02-05", "250.50", "0.00", "USD"),
  row(3, "Charlie", "draft", "2026-02-20", null, "75000", "75000", "CDF"),
  row(4, "Delta", "issued", "2026-03-01", "2026-03-31", "1200.25", "600.00", "USD"),
  row(5, "Echo", "paid", "2026-02-11", "2026-03-13", "30000", "0", "CDF"),
  row(6, "Foxtrot", "issued", "2026-03-15", "2026-04-15", "10.00", "10.00", "USD"),
];

export function makeInvoices(count: number): Invoice[] {
  return Array.from({ length: count }, (_, i) => {
    const cents = (i * 7919) % 900000;
    const total = `${String(Math.floor(cents / 100))}.${String(cents % 100).padStart(2, "0")}`;
    const day = String((i % 28) + 1).padStart(2, "0");
    return {
      id: `inv-${String(i)}`,
      number: `F-${String(i + 1).padStart(5, "0")}`,
      customer: `Client ${String(i % 37)}`,
      status: (["draft", "issued", "paid"] as const)[i % 3] ?? "draft",
      date: `2026-01-${day}`,
      due: null,
      total,
      balance: total,
      currency: i % 2 === 0 ? "USD" : "CDF",
    };
  });
}

/** Colonnes du mode local. */
export const COLUMNS: readonly GridColumn<Invoice>[] = [
  { id: "number", header: "Numéro", type: "text", accessor: (r) => r.number, width: 120 },
  { id: "customer", header: "Client", type: "text", accessor: (r) => r.customer },
  { id: "status", header: "Statut", type: "enum", accessor: (r) => r.status, options: STATUS_OPTIONS },
  { id: "date", header: "Date", type: "date", accessor: (r) => r.date },
  { id: "total", header: "Total", type: "amount", accessor: (r) => r.total, currency: (r) => r.currency, totalizable: true },
  { id: "balance", header: "Solde", type: "amount", accessor: (r) => r.balance, currency: (r) => r.currency, totalizable: true, sortable: false },
];

/** Colonnes du mode serveur : `id` = nom du champ D3 ; `total` n'existe pas côté serveur. */
export const SERVER_COLUMNS: readonly GridColumn<Invoice>[] = [
  { id: "number", header: "Numéro", type: "text", accessor: (r) => r.number },
  { id: "status", header: "Statut", type: "enum", accessor: (r) => r.status, options: STATUS_OPTIONS },
  { id: "invoice_date", header: "Date", type: "date", accessor: (r) => r.date },
  { id: "due_date", header: "Échéance", type: "date", accessor: (r) => r.due },
  { id: "total", header: "Total", type: "amount", accessor: (r) => r.total, currency: (r) => r.currency, totalizable: true },
];

export const SERVER_FIELDS: readonly ServerField[] = [
  { name: "number", kind: "string", ops: ["eq", "contains", "startswith"], sortable: false },
  { name: "status", kind: "enum", ops: ["eq", "in"], sortable: false, choices: ["draft", "issued", "paid"] },
  { name: "invoice_date", kind: "date", ops: ["eq", "gt", "gte", "lt", "lte"], sortable: true },
  { name: "due_date", kind: "date", ops: ["eq", "gt", "gte", "lt", "lte"], sortable: true },
];

export type CoreColumns = readonly ColumnDef<Invoice>[];

/** Élément d'une liste de test ; une erreur claire plutôt qu'une assertion non nulle. */
export function pick<T>(list: readonly T[], index: number): T {
  const found = list[index];
  if (found === undefined) throw new Error(`élément ${String(index)} absent du jeu de test`);
  return found;
}
