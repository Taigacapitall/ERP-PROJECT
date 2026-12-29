import type { ApiClient } from "@/api/client";
import { idempotencyHeaders } from "@/api/concurrency";
import { ApiProblem } from "@/api/problem";
import type { components } from "@/api/schema";

type Schemas = components["schemas"];
export type Item = Schemas["ItemRow"];
export type Warehouse = Schemas["WarehouseOut"];
export type Movement = Schemas["MovementRow"];
export type Count = Schemas["CountOut"];
export type CountLine = Schemas["CountLineOut"];
export type NewItem = Schemas["ItemIn"];
export type NewMovement = Schemas["MovementIn"];

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new ApiProblem(0, "unexpected_response");
  return data;
}

const key = (value: string) => ({ headers: idempotencyHeaders(value) });

/** Les paramètres D3 ne sont pas décrits dans l'OpenAPI : ils sont écrits tels quels. */
function search(values: Record<string, string>, cursor: string | null) {
  const all = cursor === null ? values : { ...values, cursor };
  return { querySerializer: () => new URLSearchParams(all).toString() };
}

export async function listItems(api: ApiClient, cursor: string | null) {
  return required((await api.http.GET("/api/v1/stock/items", search({}, cursor))).data);
}

/** Tous les articles actifs, pour les listes de choix des formulaires. */
export async function allActiveItems(api: ApiClient) {
  const items: Item[] = [];
  let cursor: string | null = null;
  do {
    const options = search({ limit: "100", "filter[is_active][eq]": "true" }, cursor);
    const page: Schemas["ItemPage"] = required((await api.http.GET("/api/v1/stock/items", options)).data);
    items.push(...page.items);
    cursor = page.next_cursor;
  } while (cursor !== null);
  return items;
}

export async function listWarehouses(api: ApiClient) {
  return required((await api.http.GET("/api/v1/stock/warehouses")).data).items;
}

export async function listMovements(api: ApiClient, cursor: string | null) {
  return required((await api.http.GET("/api/v1/stock/movements", search({}, cursor))).data);
}

export async function listCounts(api: ApiClient, cursor: string | null) {
  return required((await api.http.GET("/api/v1/stock/counts", search({}, cursor))).data);
}

export async function listAlerts(api: ApiClient) {
  return required((await api.http.GET("/api/v1/stock/alerts")).data).items;
}

export async function createItem(api: ApiClient, body: NewItem) {
  await api.http.POST("/api/v1/stock/items", { body });
}

export async function updateItem(api: ApiClient, body: Schemas["ItemPatch"]) {
  await api.http.PATCH("/api/v1/stock/items", { body });
}

export async function setItemActive(api: ApiClient, code: string, active: boolean) {
  await api.http.POST("/api/v1/stock/items/status", { body: { code, active } });
}

export async function createWarehouse(api: ApiClient, code: string, name: string) {
  await api.http.POST("/api/v1/stock/warehouses", { body: { code, name } });
}

export async function setWarehouseActive(api: ApiClient, code: string, active: boolean) {
  await api.http.POST("/api/v1/stock/warehouses/status", { body: { code, active } });
}

export async function postMovement(api: ApiClient, body: NewMovement, idempotencyKey: string) {
  await api.http.POST("/api/v1/stock/movements", { body, ...key(idempotencyKey) });
}

export async function getCount(api: ApiClient, countId: string) {
  const options = { params: { path: { count_id: countId } } };
  return required((await api.http.GET("/api/v1/stock/counts/{count_id}", options)).data);
}

export async function openCount(api: ApiClient, body: Schemas["CountIn"], idempotencyKey: string) {
  return required((await api.http.POST("/api/v1/stock/counts", { body, ...key(idempotencyKey) })).data);
}

export async function recordCount(api: ApiClient, countId: string, body: Schemas["CountLineIn"]) {
  const options = { params: { path: { count_id: countId } }, body };
  await api.http.POST("/api/v1/stock/counts/{count_id}/lines", options);
}

export async function validateCount(api: ApiClient, countId: string, idempotencyKey: string) {
  const options = { params: { path: { count_id: countId } }, ...key(idempotencyKey) };
  await api.http.POST("/api/v1/stock/counts/{count_id}/validate", options);
}

export async function cancelCount(api: ApiClient, countId: string) {
  await api.http.POST("/api/v1/stock/counts/{count_id}/cancel", { params: { path: { count_id: countId } } });
}
