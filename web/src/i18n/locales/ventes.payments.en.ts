import type { frVentesPayments } from "./ventes.payments.fr";

type Widen<T> = { readonly [K in keyof T]: T[K] extends string ? string : Widen<T[K]> };

export const enVentesPayments: Widen<typeof frVentesPayments> = {
  title: "Payments",
  listTitle: "Payment list",
  new: "Record a payment",
  all: "All",
  from: "From",
  to: "To",
  cancel: "Cancel payment",
  confirmCancel: "This payment will be cancelled. This cannot be undone.",
  cancelled: "Payment cancelled.",
  recorded: "Payment recorded",
  unknownName: "…",
  noNumber: "no number",
  noAllocation: "None",
  allocationSummary: "{{total}}: {{numbers}}",
  columns: {
    date: "Date",
    customer: "Customer",
    amount: "Amount",
    method: "Method",
    reference: "Reference",
    status: "Status",
    allocations: "Allocations",
  },
  method: { CASH: "Cash", BANK_TRANSFER: "Bank transfer", MOBILE_MONEY: "Mobile money" },
  status: { RECORDED: "Recorded", CANCELLED: "Cancelled" },
  empty: { title: "No payments", body: "Recorded payments will appear here." },
  form: {
    title: "Record a payment",
    description: "Allocating to invoices is optional.",
    currency: "Currency",
    chooseCustomer: "Choose a customer from the list.",
    required: "This field is required.",
    allocations: "Allocate to unpaid invoices",
    noInvoices: "No unpaid invoice in this currency.",
    allocate: "Invoice {{number}} of {{date}}, amount due {{due}}",
    submit: "Record",
  },
};
