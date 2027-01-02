import type { ApiClient } from "@/api/client";
import { idempotencyHeaders } from "@/api/concurrency";
import { ApiProblem } from "@/api/problem";
import type { components, paths } from "@/api/schema";

type Schemas = components["schemas"];
export type Account = Schemas["TreasuryAccountOut"];
export type Movement = Schemas["TreasuryMovementOut"];
export type Payable = Schemas["TreasuryPayableOut"];
export type Closing = Schemas["TreasuryClosingOut"];
export type Thresholds = Schemas["TreasuryThresholdsOut"];
type Body<P extends keyof paths> = paths[P] extends { post: { requestBody: { content: { "application/json": infer B } } } } ? B : never;
export type NewAccount = Body<"/api/v1/treasury/accounts">;
export type NewMovement = Body<"/api/v1/treasury/movements">;
export type NewPayment = Body<"/api/v1/treasury/supplier-payments">;
export type NewClosing = Body<"/api/v1/treasury/closings">;
export type StatementPreview = Schemas["StatementPreview"];
export interface Filters {
  date_from?: string;
  date_to?: string;
  account_id?: string;
  category?: string;
  person?: string;
  status?: "PENDING" | "VALIDATED" | "REJECTED";
}

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new ApiProblem(0, "unexpected_response");
  return data;
}

const key = (value: string) => ({ headers: idempotencyHeaders(value) });
const movement = (id: string) => ({ params: { path: { movement_id: id } } });

export const listAccounts = async (api: ApiClient) => required((await api.http.GET("/api/v1/treasury/accounts")).data).items;
export const listClosings = async (api: ApiClient) => required((await api.http.GET("/api/v1/treasury/closings")).data).items;
export const listUnassigned = async (api: ApiClient) => required((await api.http.GET("/api/v1/treasury/unassigned")).data).items;
export const listPayables = async (api: ApiClient) => required((await api.http.GET("/api/v1/treasury/payables")).data).items;
export const getThresholds = async (api: ApiClient) => required((await api.http.GET("/api/v1/treasury/settings")).data);
export const getReport = async (api: ApiClient, query: Filters) =>
  required((await api.http.GET("/api/v1/treasury/movements", { params: { query } })).data);
export const exportReport = async (api: ApiClient, query: Filters): Promise<Blob> =>
  required((await api.http.GET("/api/v1/treasury/movements.xlsx", { params: { query }, parseAs: "blob" })).data);
export const getAttachment = async (api: ApiClient, id: string): Promise<Blob> =>
  required((await api.http.GET("/api/v1/treasury/movements/{movement_id}/attachment", { ...movement(id), parseAs: "blob" })).data);

export async function saveThresholds(api: ApiClient, body: Thresholds) {
  await api.http.PUT("/api/v1/treasury/settings", { body });
}
export async function createAccount(api: ApiClient, body: NewAccount) {
  await api.http.POST("/api/v1/treasury/accounts", { body });
}
export async function recordMovement(api: ApiClient, body: NewMovement, idempotencyKey: string) {
  await api.http.POST("/api/v1/treasury/movements", { body, ...key(idempotencyKey) });
}
export async function approve(api: ApiClient, id: string, idempotencyKey: string) {
  await api.http.POST("/api/v1/treasury/movements/{movement_id}/approve", { ...movement(id), ...key(idempotencyKey) });
}
export async function reject(api: ApiClient, id: string, reason: string, idempotencyKey: string) {
  await api.http.POST("/api/v1/treasury/movements/{movement_id}/reject", { ...movement(id), body: { reason }, ...key(idempotencyKey) });
}
export async function reverse(api: ApiClient, id: string, reason: string, idempotencyKey: string) {
  await api.http.POST("/api/v1/treasury/movements/{movement_id}/reverse", { ...movement(id), body: { reason }, ...key(idempotencyKey) });
}
export async function assignReceipt(api: ApiClient, paymentId: string, accountId: string, idempotencyKey: string) {
  const options = { params: { path: { payment_id: paymentId } }, body: { account_id: accountId }, ...key(idempotencyKey) };
  await api.http.POST("/api/v1/treasury/unassigned/{payment_id}/assign", options);
}
export async function paySupplier(api: ApiClient, body: NewPayment, idempotencyKey: string) {
  await api.http.POST("/api/v1/treasury/supplier-payments", { body, ...key(idempotencyKey) });
}
export async function closeAccount(api: ApiClient, body: NewClosing, idempotencyKey: string) {
  await api.http.POST("/api/v1/treasury/closings", { body, ...key(idempotencyKey) });
}
export async function explainClosing(api: ApiClient, id: string, explanation: string, idempotencyKey: string) {
  const options = { params: { path: { closing_id: id } }, body: { explanation }, ...key(idempotencyKey) };
  await api.http.POST("/api/v1/treasury/closings/{closing_id}/explain", options);
}

/** Envoi multipart : le navigateur écrit lui-même la frontière. */
function upload(file: File) {
  const form = new FormData();
  form.append("file", file);
  return { body: { file: "" }, bodySerializer: () => form };
}

export async function previewStatement(api: ApiClient, file: File, headerRow: number) {
  const options = { params: { query: { header_row: headerRow } }, ...upload(file) };
  return required((await api.http.POST("/api/v1/treasury/statements/preview", options)).data);
}
export async function importStatement(api: ApiClient, file: File, accountId: string, mapping: StatementPreview["mapping"], headerRow: number, monthFirst: boolean) {
  const columns = Object.fromEntries(Object.entries(mapping).filter(([, column]) => column !== null)) as { date: number };
  const query = { ...columns, account_id: accountId, header_row: headerRow, month_first: monthFirst };
  return required((await api.http.POST("/api/v1/treasury/statements", { params: { query }, ...upload(file) })).data);
}
export const reconcile = async (api: ApiClient, accountId: string) =>
  required((await api.http.GET("/api/v1/treasury/statements/reconciliation", { params: { query: { account_id: accountId } } })).data);
export async function removeStatement(api: ApiClient, id: string) {
  await api.http.DELETE("/api/v1/treasury/statements/{batch_id}", { params: { path: { batch_id: id } } });
}
