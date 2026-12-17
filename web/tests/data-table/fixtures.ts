import type { ColumnDef } from "@/components/data-table/types";

export interface Line {
  readonly id: string;
  readonly label: string | null;
  readonly amount: string | null;
  readonly currency: string | null;
  readonly day: string | null;
  readonly status: string | null;
}

export function line(id: string, changes: Partial<Line> = {}): Line {
  return {
    id,
    label: "Ciment",
    amount: "10.00",
    currency: "USD",
    day: "2026-12-16",
    status: "draft",
    ...changes,
  };
}

export const columns: readonly ColumnDef<Line>[] = [
  { id: "label", header: "label", type: "text", accessor: (r) => r.label, editable: true },
  {
    id: "amount",
    header: "amount",
    type: "amount",
    accessor: (r) => r.amount,
    currency: (r) => r.currency,
    totalizable: true,
    editable: true,
  },
  { id: "day", header: "day", type: "date", accessor: (r) => r.day, editable: true },
  {
    id: "status",
    header: "status",
    type: "enum",
    accessor: (r) => r.status,
    options: [
      { value: "draft", label: "Brouillon" },
      { value: "validated", label: "Validée" },
    ],
    editable: true,
  },
  { id: "id", header: "id", type: "text", accessor: (r) => r.id, sortable: false },
];
