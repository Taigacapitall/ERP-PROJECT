// Décor commun des tests d'écrans E4b : réponses typées par le schéma généré.
import { render } from "@testing-library/react";
import type { ReactElement } from "react";

import type { components } from "@/api/schema";

import { installBench } from "../data-table/grid/bench";
import { harness } from "./harness";
import type { me } from "../auth/fake-api";

type Schemas = components["schemas"];
export type CustomerItem = Schemas["CustomerListItem"];
export type PaymentItem = Schemas["PaymentListItem"];
export type UnpaidItem = Schemas["UnpaidInvoiceListItem"];

export const uuid = (n: number) => `10000000-0000-4000-8000-${String(n).padStart(12, "0")}`;

export function customer(n: number, name: string, overrides: Partial<CustomerItem> = {}): CustomerItem {
  return {
    partner: { id: uuid(n), name, partner_type: "client", nif: null, rccm: null, address: null },
    contacts: [],
    payment_terms: { days: 30, label: "30j" },
    preferred_currency: "USD",
    is_active: true,
    version: 3,
    etag: '"v3"',
    updated_at: "2026-12-01T10:00:00Z",
    ...overrides,
  };
}

export function payment(n: number, customerNumber: number, overrides: Partial<PaymentItem> = {}): PaymentItem {
  return {
    id: uuid(1000 + n),
    customer_id: uuid(customerNumber),
    amount: { amount: "100.00", currency: "USD" },
    payment_date: "2026-12-10",
    method: "CASH",
    reference: null,
    order_id: null,
    status: "RECORDED",
    allocations: [],
    version: 2,
    etag: '"v2"',
    updated_at: "2026-12-10T10:00:00Z",
    ...overrides,
  };
}

export function unpaid(n: number, currency: "USD" | "CDF", number: string): UnpaidItem {
  const money = (amount: string) => ({ amount, currency });
  return {
    id: uuid(2000 + n),
    invoice: {
      id: uuid(2000 + n),
      customer_id: uuid(1),
      invoice_date: "2026-11-01",
      due_date: "2026-12-01",
      currency,
      lines: [],
      invoice_type: "vente",
      number,
      status: "VALIDATED",
      order_id: null,
      original_invoice_id: null,
      original_invoice_number: null,
      total_ht: money("100.00"),
      total_vat: money("16.00"),
      total_ttc: money("116.00"),
      paid_amount: money("0.00"),
      fiscal_stamp: null,
      rejection_reason: null,
    },
    customer_name: "Alpha",
    credited: money("0.00"),
    paid: money("0.00"),
    net_due: money("116.00"),
    days_overdue: 0,
    version: 1,
    etag: '"v1"',
    updated_at: "2026-11-01T10:00:00Z",
  };
}

export const page = <T,>(items: readonly T[]) => ({ items, next_cursor: null, has_more: false });

/** Monte un écran ; `urls` garde les adresses demandées (le faux serveur ne garde que les chemins). */
export function mount(screenElement: ReactElement, overrides: Parameters<typeof me>[0] = {}) {
  const urls: URL[] = [];
  const bench = installBench({ height: 640, width: 1400 });
  const kit = harness(overrides, (request) => {
    urls.push(new URL(request.url));
  });
  const view = () => render(screenElement, { wrapper: kit.wrapper });
  const requests = (path: string) => urls.filter((url) => url.pathname === path);
  return { ...kit, view, requests, bench };
}
