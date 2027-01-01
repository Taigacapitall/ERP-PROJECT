import type { ApiClient } from "@/api/client";
import { idempotencyHeaders } from "@/api/concurrency";
import { ApiProblem } from "@/api/problem";
import type { components, paths } from "@/api/schema";

type Schemas = components["schemas"];
export type Supplier = Schemas["SupplierItem"];
export type PurchaseOrder = Schemas["PurchaseOrderItem"];
export type SupplierInvoice = Schemas["SupplierInvoiceItem"];
type Body<P extends keyof paths> = paths[P] extends { post: { requestBody: { content: { "application/json": infer B } } } } ? B : never;
export type NewSupplier = Body<"/api/v1/purchases/suppliers">;
export type NewOrder = Body<"/api/v1/purchases/orders">;
export type NewReceipt = Body<"/api/v1/purchases/orders/{order_id}/receipts">;
export type NewInvoice = Body<"/api/v1/purchases/invoices">;

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new ApiProblem(0, "unexpected_response");
  return data;
}

const key = (value: string) => ({ headers: idempotencyHeaders(value) });
const page = (cursor: string | null) => ({
  querySerializer: () => new URLSearchParams(cursor === null ? {} : { cursor }).toString(),
});

export const listSuppliers = async (api: ApiClient, cursor: string | null) =>
  required((await api.http.GET("/api/v1/purchases/suppliers", page(cursor))).data);
export const listOrders = async (api: ApiClient, cursor: string | null) =>
  required((await api.http.GET("/api/v1/purchases/orders", page(cursor))).data);
export const listSupplierInvoices = async (api: ApiClient, cursor: string | null) =>
  required((await api.http.GET("/api/v1/purchases/invoices", page(cursor))).data);
export const getCatalog = async (api: ApiClient) => required((await api.http.GET("/api/v1/purchases/catalog")).data);
export type Catalog = Awaited<ReturnType<typeof getCatalog>>;
export const listDebts = async (api: ApiClient) => required((await api.http.GET("/api/v1/purchases/debts")).data).items;

export async function createSupplier(api: ApiClient, body: NewSupplier, idempotencyKey: string) {
  await api.http.POST("/api/v1/purchases/suppliers", { body, ...key(idempotencyKey) });
}

export async function setSupplierActive(api: ApiClient, id: string, active: boolean) {
  const options = { params: { path: { supplier_id: id } } };
  await (active
    ? api.http.POST("/api/v1/purchases/suppliers/{supplier_id}/activate", options)
    : api.http.POST("/api/v1/purchases/suppliers/{supplier_id}/deactivate", options));
}

export async function createOrder(api: ApiClient, body: NewOrder, idempotencyKey: string) {
  await api.http.POST("/api/v1/purchases/orders", { body, ...key(idempotencyKey) });
}

export async function orderAction(api: ApiClient, id: string, action: "confirm" | "cancel") {
  const options = { params: { path: { order_id: id } } };
  await (action === "confirm"
    ? api.http.POST("/api/v1/purchases/orders/{order_id}/confirm", options)
    : api.http.POST("/api/v1/purchases/orders/{order_id}/cancel", options));
}

export async function receiveGoods(api: ApiClient, orderId: string, body: NewReceipt, idempotencyKey: string) {
  const options = { params: { path: { order_id: orderId } }, body, ...key(idempotencyKey) };
  await api.http.POST("/api/v1/purchases/orders/{order_id}/receipts", options);
}

export async function recordInvoice(api: ApiClient, body: NewInvoice, idempotencyKey: string) {
  await api.http.POST("/api/v1/purchases/invoices", { body, ...key(idempotencyKey) });
}

export async function cancelSupplierInvoice(api: ApiClient, id: string) {
  await api.http.POST("/api/v1/purchases/invoices/{invoice_id}/cancel", { params: { path: { invoice_id: id } } });
}
