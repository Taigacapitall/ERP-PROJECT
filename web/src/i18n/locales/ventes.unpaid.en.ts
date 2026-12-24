import type { frVentesUnpaid } from "./ventes.unpaid.fr";

type Widen<T> = { readonly [K in keyof T]: T[K] extends string ? string : Widen<T[K]> };

export const enVentesUnpaid: Widen<typeof frVentesUnpaid> = {
  title: "Unpaid",
  listTitle: "Unpaid invoices",
  exportName: "unpaid",
  overdueOnly: "Past due only",
  asOf: "As of",
  empty: { title: "Nothing unpaid", body: "All issued invoices are settled." },
  columns: {
    number: "No.",
    customer: "Customer",
    due: "Due date",
    days: "Days overdue",
    total: "Total",
    paid: "Paid",
    balance: "Balance",
  },
};
