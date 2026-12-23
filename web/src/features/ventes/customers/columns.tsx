import type { ManagedColumn, ManagedDataTableProps } from "@/components/data-table";

import type { CustomerListItem } from "../api";
import { StatusPill } from "../components/StatusPill";

export const CUSTOMER_FIELDS: NonNullable<ManagedDataTableProps<CustomerListItem>["serverFields"]> = [
  { name: "id", kind: "id", ops: ["eq", "in"], sortable: true },
  { name: "name", kind: "string", ops: ["contains"], sortable: true },
  { name: "nif", kind: "string", ops: ["contains"], sortable: false },
  { name: "is_active", kind: "bool", ops: ["eq"], sortable: false },
  { name: "preferred_currency", kind: "enum", ops: ["eq", "in"], sortable: false, choices: ["USD", "CDF"] },
  { name: "updated_at", kind: "datetime", ops: ["gt", "gte", "lt", "lte"], sortable: true },
];

export interface CustomerHeaders {
  readonly name: string;
  readonly nif: string;
  readonly rccm: string;
  readonly address: string;
  readonly currency: string;
  readonly terms: string;
  readonly active: string;
  readonly termsText: (label: string, days: number) => string;
  readonly activeText: string;
  readonly inactiveText: string;
  readonly createdMark: string;
}

/** `name` et `is_active` sont filtrés par la barre d'actions : pas de second filtre dans la grille. */
export function customerColumns(text: CustomerHeaders, highlighted: string | null): readonly ManagedColumn<CustomerListItem>[] {
  return [
    {
      id: "name",
      header: text.name,
      type: "text",
      accessor: (row) => row.partner.name,
      editable: true,
      hideable: false,
      filterable: false,
      width: 240,
      cell: ({ row, text: value }) =>
        row.partner.id === highlighted ? (
          <strong>
            {value} <span className="text-t-legende">{text.createdMark}</span>
          </strong>
        ) : (
          value
        ),
    },
    { id: "nif", header: text.nif, type: "text", accessor: (row) => row.partner.nif, editable: true },
    { id: "rccm", header: text.rccm, type: "text", accessor: (row) => row.partner.rccm, editable: true },
    { id: "address", header: text.address, type: "text", accessor: (row) => row.partner.address, editable: true, width: 240 },
    {
      id: "preferred_currency",
      header: text.currency,
      type: "enum",
      accessor: (row) => row.preferred_currency,
      options: [
        { value: "USD", label: "USD" },
        { value: "CDF", label: "CDF" },
      ],
    },
    {
      id: "payment_terms",
      header: text.terms,
      type: "text",
      accessor: (row) => text.termsText(row.payment_terms.label, row.payment_terms.days),
    },
    {
      id: "is_active",
      header: text.active,
      type: "text",
      accessor: (row) => (row.is_active ? text.activeText : text.inactiveText),
      filterable: false,
      cell: ({ row }) => {
        const state = row.is_active ? "active" : "inactive";
        return <StatusPill state={state} />;
      },
    },
  ];
}
