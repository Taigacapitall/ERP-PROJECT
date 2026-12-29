import type { ApiClient } from "@/api/client";
import { idempotencyHeaders } from "@/api/concurrency";
import { ApiProblem } from "@/api/problem";
import type { components } from "@/api/schema";

export type DgiEntry = components["schemas"]["DgiEntryOut"];
export type Scenario = "accept" | "reject" | "outage";

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new ApiProblem(0, "unexpected_response");
  return data;
}

export async function listEntries(api: ApiClient) {
  return required((await api.http.GET("/api/v1/dgi/entries")).data).items;
}

export async function submitInvoice(api: ApiClient, invoiceId: string, scenario: Scenario, key: string) {
  const options = { body: { invoice_id: invoiceId, scenario }, headers: idempotencyHeaders(key) };
  return required((await api.http.POST("/api/v1/dgi/submissions", options)).data);
}

export async function retryEntry(api: ApiClient, serial: string, scenario: Scenario, key: string) {
  const options = {
    params: { path: { serial_number: serial } },
    body: { scenario },
    headers: idempotencyHeaders(key),
  };
  return required((await api.http.POST("/api/v1/dgi/entries/{serial_number}/retry", options)).data);
}
