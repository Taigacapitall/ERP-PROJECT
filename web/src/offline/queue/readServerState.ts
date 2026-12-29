// J3b-4 : lecture EN DIRECT (jamais le cache J1) de ce que le serveur détient à propos d'une saisie refusée.
import type { Operation } from "@vorpal/offline-core";

import type { ApiClient } from "@/api/client";
import { ApiProblem } from "@/api/problem";
import { getCustomer, getInvoice } from "@/features/ventes/api";

export type BlockState = "found" | "absent" | "forbidden" | "unavailable";
export type Money = { readonly amount: string; readonly currency: string };
export type Value =
  | { readonly type: "text"; readonly text: string }
  | { readonly type: "flag"; readonly on: boolean }
  | { readonly type: "money"; readonly money: Money }
  | { readonly type: "status"; readonly status: "DRAFT" | "VALIDATED" | "CERTIFIED" | "REJECTED" };
export type RowName = "name" | "nif" | "rccm" | "address" | "active" | "number" | "state" | "total" | "paid" | "due" | "amount" | "payment_date" | "reference";
export interface Block {
  readonly about: "customer" | "invoice" | "payment";
  readonly state: BlockState;
  readonly rows: readonly (readonly [RowName, Value])[];
}

const text = (value: string | null | undefined): Value => ({ type: "text", text: value ?? "—" });
const money = (value: Money | null | undefined): Value => (value ? { type: "money", money: value } : text(null));

async function block(about: Block["about"], read: () => Promise<Block["rows"]>): Promise<Block> {
  try {
    return { about, state: "found", rows: await read() };
  } catch (error) {
    const status = error instanceof ApiProblem ? error.status : 0;
    return { about, state: status === 404 ? "absent" : status === 403 ? "forbidden" : "unavailable", rows: [] };
  }
}

const customer = (api: ApiClient, id: string) =>
  block("customer", async () => {
    const found = await getCustomer(api, id);
    const { name, nif, rccm, address } = found.partner;
    return [["name", text(name)], ["nif", text(nif)], ["rccm", text(rccm)], ["address", text(address)], ["active", { type: "flag", on: found.is_active }]];
  });

const invoice = (api: ApiClient, id: string) =>
  block("invoice", async () => {
    const { data } = await getInvoice(api, id);
    const found = data.invoice;
    return [
      ["number", text(found.number)],
      ["state", { type: "status", status: found.status }],
      ["total", money(found.total_ttc)],
      ["paid", money(data.paid)],
      ["due", money(data.net_due)],
    ];
  });

const payment = (api: ApiClient, id: string) =>
  block("payment", async () => {
    const { data } = await api.http.GET("/api/v1/payments/{payment_id}", { params: { path: { payment_id: id } } });
    if (data === undefined) throw new ApiProblem(0, "unexpected_response");
    return [["amount", money(data.amount)], ["payment_date", text(data.payment_date)], ["reference", text(data.reference)]];
  });

export function readServerState(api: ApiClient, operation: Operation): Promise<Block[]> {
  const body = operation.body as { customer_id?: string; allocations?: readonly { invoice_id: string }[] };
  if (operation.kind === "customer.create") return Promise.all([customer(api, operation.entityId)]);
  const related = body.customer_id === undefined ? [] : [customer(api, body.customer_id)];
  if (operation.kind === "invoice.draft") return Promise.all([invoice(api, operation.entityId), ...related]);
  return Promise.all([payment(api, operation.entityId), ...related, ...(body.allocations ?? []).map((part) => invoice(api, part.invoice_id))]);
}
