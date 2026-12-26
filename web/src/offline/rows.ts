// Traduction des réponses de l'API en lignes de cache. Aucune règle métier : les données restent telles que reçues.
import type { CachedRow, ListName } from "@vorpal/offline-core";

import type { CustomerListItem, InvoiceListItem, PaymentListItem, UnpaidItem } from "@/features/ventes/api";

export interface ListItems {
  readonly customers: CustomerListItem;
  readonly invoices: InvoiceListItem;
  readonly payments: PaymentListItem;
  readonly unpaid: UnpaidItem;
}

const TO_ROW: { readonly [L in ListName]: (item: ListItems[L]) => CachedRow } = {
  customers: (item) => ({ id: item.partner.id, version: item.version, sort: item.updated_at, data: item }),
  invoices: (item) => ({ id: item.id, version: item.version, sort: item.invoice_date, data: item }),
  payments: (item) => ({ id: item.id, version: item.version, sort: item.payment_date, data: item }),
  unpaid: (item) => ({ id: item.id, version: item.version, sort: item.invoice.due_date, data: item }),
};

export function toCachedRow(list: ListName, item: unknown): CachedRow {
  return (TO_ROW[list] as (value: unknown) => CachedRow)(item);
}

export function cachedItems<L extends ListName>(_list: L, rows: readonly CachedRow[]): readonly ListItems[L][] {
  return rows.map((row) => row.data as ListItems[L]);
}
