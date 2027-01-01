import type { frVentes, frVentesErrors } from "./ventes.fr";
import { enVentesCustomers } from "./ventes.customers.en";
import { enVentesPayments } from "./ventes.payments.en";
import { enVentesInvoices } from "./ventes.invoices.en";
import { enVentesInvoiceForm } from "./ventes.invoice-form.en";
import { enVentesUnpaid } from "./ventes.unpaid.en";

type Widen<T> = { readonly [K in keyof T]: T[K] extends string ? string : Widen<T[K]> };

export const enVentes: Widen<typeof frVentes> = {
  state: {
    draft: "Draft",
    issued: "Issued",
    paid: "Paid",
    overdue: "Overdue",
    cancelled: "Cancelled",
    credit_note: "Credit note",
    rejected: "Rejected",
    active: "Active",
    inactive: "Inactive",
    alertMark: "!",
  },
  readOnly: {
    banner: "Read-only subscription: you can still view data, but changes are blocked.",
    reason: "Unavailable: read-only subscription.",
    noPermission: "You are not allowed to do this.",
  },
  list: {
    loading: "Loading…",
    empty: "Nothing to show.",
    error: "The list could not be loaded.",
    retry: "Retry",
    loadMore: "Load more",
  },
  confirm: {
    cancel: "Cancel",
    confirm: "Confirm",
  },
  customers: enVentesCustomers,
  payments: enVentesPayments,
  invoices: enVentesInvoices,
  invoiceForm: enVentesInvoiceForm,
  unpaid: enVentesUnpaid,
};

export const enVentesErrors: Widen<typeof frVentesErrors> = {
  customer_inactive: "This customer is deactivated: no new invoice. Issued invoices can still be paid.",
  subscription_read_only: "Read-only subscription: changes are not possible.",
  version_conflict: "This item was changed in the meantime. Reload it and try again.",
  precondition_required: "The item version is required. Reload the page.",
  invalid_if_match: "The version sent is invalid. Reload the page.",
  if_match_unsupported: "This operation does not support version checks.",
  idempotency_in_progress: "The same request is already running. Wait and try again.",
  idempotency_key_required: "The request is incomplete. Start again.",
  idempotency_key_reuse: "This request was already sent with different data. Start again.",
  invalid_idempotency_key: "The request is invalid. Start again.",
  duplicate_id: "This item already exists.",
  invalid_filter: "This filter is not accepted.",
  invalid_sort: "This sort order is not accepted.",
  invalid_query: "This search is not valid.",
  invalid_limit: "The requested number of rows is not valid.",
  invalid_cursor: "The list has changed. Reload it.",
  cursor_expired: "The list has expired. Reload it.",
  xlsx_too_large: "The Excel export is too large: narrow the filters.",
  xlsx_unavailable: "Excel export is not available on this server.",
  pdf_unavailable: "PDF is not available on this server.",
  module_unavailable: "The Sales module is not available for this company.",
  sales_not_found_error: "Item not found.",
  sales_validation_error: "The data does not meet the sales rules.",
  sales_conflict_error: "The operation is not possible in the current state.",
  sales_compliance_error: "The operation is not compliant.",
};
