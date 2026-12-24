import type { ApiClient } from "@/api/client";
import { idempotencyHeaders, ifMatchHeaders } from "@/api/concurrency";
import { ApiProblem } from "@/api/problem";
import type { components } from "@/api/schema";
import type { ExportFormat, ExportOutcome } from "@/components/data-table";

type Schemas = components["schemas"];

export type Customer = Schemas["CustomerOut"];
export type CustomerListItem = Schemas["CustomerPage"]["items"][number];
export type CustomerStatement = Schemas["CustomerStatementOut"];
export type Invoice = Schemas["InvoiceOut"];
export type InvoiceListItem = Schemas["InvoicePage"]["items"][number];
export type InvoiceView = Schemas["InvoiceViewOut"];
export type Payment = Schemas["PaymentOut"];
export type PaymentListItem = Schemas["PaymentPage"]["items"][number];
export type UnpaidItem = Schemas["UnpaidInvoicePage"]["items"][number];
export type InvoiceSummary = Schemas["InvoiceSummaryOut"];
export type TaxGroup = Schemas["TaxGroupOut"];

/** Paramètres D3 déjà écrits : `[["filter[name][contains]", "al"], ["sort", "-name"]]`. */
export type ListParams = readonly (readonly [string, string])[];

export interface Versioned<T> {
  readonly data: T;
  readonly etag: string | null;
}

export type WriteResult<T> =
  | { readonly ok: true; readonly data: T; readonly etag: string | null }
  | { readonly ok: false; readonly problem: ApiProblem };

export interface CustomerDraft {
  readonly name: string;
  readonly nif?: string | null;
  readonly rccm?: string | null;
  readonly address?: string | null;
  readonly contacts?: readonly {
    readonly name: string;
    readonly email?: string | null;
    readonly phone?: string | null;
    readonly role?: string | null;
  }[];
  readonly payment_terms_days?: number | null;
  readonly payment_terms_label?: string | null;
  readonly preferred_currency?: string | null;
}

export type CustomerPatch = Partial<Pick<CustomerDraft, "name" | "nif" | "rccm" | "address">>;

export interface InvoiceLineDraft {
  readonly item_code?: string | null;
  readonly designation?: string | null;
  readonly quantity?: string;
  readonly unit_price_ht?: string | null;
  readonly discount_percent?: string;
  readonly tax_group?: string | null;
}

export interface InvoiceDraft {
  readonly customer_id: string;
  readonly due_date: string;
  readonly lines: readonly InvoiceLineDraft[];
  readonly currency?: string | null;
  readonly invoice_date?: string | null;
}

export interface PaymentDraft {
  readonly customer_id: string;
  readonly amount: string;
  readonly currency: string;
  readonly method: Payment["method"];
  readonly payment_date?: string | null;
  readonly reference?: string | null;
  readonly allocations?: readonly { readonly invoice_id: string; readonly amount: string }[];
}

export interface InvoiceExportParams {
  readonly customer_id?: string;
  readonly status?: Invoice["status"];
  readonly invoice_type?: Invoice["invoice_type"];
  readonly unpaid_only?: boolean;
  readonly date_from?: string;
  readonly date_to?: string;
  readonly as_of?: string;
}

function required<T>(data: T | undefined): T {
  if (data === undefined) {
    throw new ApiProblem(0, "unexpected_response");
  }
  return data;
}

function listOptions(params: ListParams, signal: AbortSignal | undefined) {
  const search = new URLSearchParams(params.map(([name, value]) => [name, value])).toString();
  return { querySerializer: () => search, ...(signal === undefined ? {} : { signal }) };
}

function withSignal(signal: AbortSignal | undefined) {
  return signal === undefined ? {} : { signal };
}

// ------------------------------------------------------------------ lectures
export async function listCustomers(api: ApiClient, params: ListParams, signal?: AbortSignal) {
  const { data } = await api.http.GET("/api/v1/customers", listOptions(params, signal));
  return required(data);
}

export async function getCustomer(api: ApiClient, id: string, signal?: AbortSignal): Promise<Customer> {
  const { data } = await api.http.GET("/api/v1/customers/{customer_id}", {
    params: { path: { customer_id: id } },
    ...withSignal(signal),
  });
  return required(data);
}

export async function customerStatement(api: ApiClient, id: string, signal?: AbortSignal): Promise<CustomerStatement> {
  const { data } = await api.http.GET("/api/v1/customers/{customer_id}/statement", {
    params: { path: { customer_id: id } },
    ...withSignal(signal),
  });
  return required(data);
}

export async function listInvoices(api: ApiClient, params: ListParams, signal?: AbortSignal) {
  const { data } = await api.http.GET("/api/v1/invoices", listOptions(params, signal));
  return required(data);
}

export async function getInvoice(api: ApiClient, id: string, signal?: AbortSignal): Promise<Versioned<InvoiceView>> {
  const { data, response } = await api.http.GET("/api/v1/invoices/{invoice_id}", {
    params: { path: { invoice_id: id } },
    ...withSignal(signal),
  });
  return { data: required(data), etag: response.headers.get("ETag") };
}

export async function listPayments(api: ApiClient, params: ListParams, signal?: AbortSignal) {
  const { data } = await api.http.GET("/api/v1/payments", listOptions(params, signal));
  return required(data);
}

export async function listUnpaid(api: ApiClient, params: ListParams, signal?: AbortSignal) {
  const { data } = await api.http.GET("/api/v1/unpaid-invoices", listOptions(params, signal));
  return required(data);
}

/** 1 à 50 identifiants ; les inconnus sont absents de la réponse. */
export async function invoiceSummaries(
  api: ApiClient,
  ids: readonly string[],
  signal?: AbortSignal,
): Promise<readonly InvoiceSummary[]> {
  const { data } = await api.http.GET("/api/v1/invoice-summaries", {
    params: { query: { id: [...ids] } },
    ...withSignal(signal),
  });
  return required(data).items;
}

export async function taxGroups(api: ApiClient, signal?: AbortSignal): Promise<readonly TaxGroup[]> {
  const { data } = await api.http.GET("/api/v1/tax-groups", withSignal(signal));
  return required(data).items;
}

export async function downloadInvoicePdf(api: ApiClient, id: string, signal?: AbortSignal): Promise<Blob> {
  const { data } = await api.http.GET("/api/v1/invoices/{invoice_id}/pdf", {
    params: { path: { invoice_id: id } },
    parseAs: "blob",
    ...withSignal(signal),
  });
  return required<Blob>(data);
}

function exportFailure(problem: ApiProblem): ExportOutcome {
  if (problem.status === 0) return { ok: false, code: "export_network" };
  if (problem.status === 403) return { ok: false, code: "export_forbidden" };
  const tooMany = problem.code === "sales_validation_error" || problem.code === "xlsx_too_large";
  return { ok: false, code: problem.status === 422 && tooMany ? "export_too_many_rows" : "export_failed" };
}

/** L'appelant ne passe que des filtres exprimables ici : jamais un export plus large que l'écran (C-7). */
export async function exportInvoices(
  api: ApiClient,
  format: ExportFormat,
  params: InvoiceExportParams,
  signal?: AbortSignal,
  /** E4c : le problème d'origine, pour un message dédié (ex. `xlsx_unavailable`). */
  onProblem?: (problem: ApiProblem) => void,
): Promise<ExportOutcome> {
  const options = { params: { query: { ...params } }, parseAs: "blob" as const, ...withSignal(signal) };
  try {
    const { data } =
      format === "xlsx"
        ? await api.http.GET("/api/v1/invoices/export.xlsx", options)
        : await api.http.GET("/api/v1/invoices/export.csv", options);
    return { ok: true, file: { filename: `factures.${format}`, blob: required<Blob>(data) } };
  } catch (error) {
    if (error instanceof ApiProblem) {
      onProblem?.(error);
      return exportFailure(error);
    }
    throw error;
  }
}

// ------------------------------------------------------------------ écritures (C-11)
async function write<T>(run: () => Promise<{ data?: unknown; response: Response }>): Promise<WriteResult<T>> {
  try {
    const { data, response } = await run();
    return { ok: true, data: (data ?? null) as T, etag: response.headers.get("ETag") };
  } catch (error) {
    if (error instanceof ApiProblem) return { ok: false, problem: error };
    throw error;
  }
}

function keyHeaders(idempotencyKey: string | undefined): Record<string, string> {
  return idempotencyKey === undefined ? {} : idempotencyHeaders(idempotencyKey);
}

export function createCustomer(
  api: ApiClient,
  args: { readonly id?: string; readonly idempotencyKey?: string; readonly payload: CustomerDraft },
): Promise<WriteResult<Customer>> {
  const draft = args.payload;
  const body: Schemas["CustomerCreate"] = {
    id: args.id ?? null,
    name: draft.name,
    nif: draft.nif ?? null,
    rccm: draft.rccm ?? null,
    address: draft.address ?? null,
    contacts: (draft.contacts ?? []).map((contact) => ({
      name: contact.name,
      email: contact.email ?? null,
      phone: contact.phone ?? null,
      role: contact.role ?? null,
    })),
    payment_terms_days: draft.payment_terms_days ?? null,
    payment_terms_label: draft.payment_terms_label ?? null,
    preferred_currency: draft.preferred_currency ?? null,
  };
  return write(() => api.http.POST("/api/v1/customers", { body, headers: keyHeaders(args.idempotencyKey) }));
}

export function patchCustomer(
  api: ApiClient,
  args: { readonly id: string; readonly version: number; readonly payload: CustomerPatch },
): Promise<WriteResult<Customer>> {
  // `null` = inchangé (contrat D5).
  const body: Schemas["CustomerUpdate"] = {
    name: args.payload.name ?? null,
    nif: args.payload.nif ?? null,
    rccm: args.payload.rccm ?? null,
    address: args.payload.address ?? null,
    contacts: null,
    payment_terms_days: null,
    payment_terms_label: null,
    preferred_currency: null,
  };
  return write(() =>
    api.http.PATCH("/api/v1/customers/{customer_id}", {
      params: { path: { customer_id: args.id } },
      body,
      headers: ifMatchHeaders(args.version),
    }),
  );
}

export function setCustomerActive(
  api: ApiClient,
  args: { readonly id: string; readonly version: number; readonly payload: { readonly active: boolean } },
): Promise<WriteResult<Customer>> {
  const options = { params: { path: { customer_id: args.id } }, headers: ifMatchHeaders(args.version) };
  return write(() =>
    args.payload.active
      ? api.http.POST("/api/v1/customers/{customer_id}/reactivate", options)
      : api.http.POST("/api/v1/customers/{customer_id}/deactivate", options),
  );
}

export function createDraftInvoice(
  api: ApiClient,
  args: { readonly id?: string; readonly idempotencyKey?: string; readonly payload: InvoiceDraft },
): Promise<WriteResult<Invoice>> {
  const draft = args.payload;
  const body: Schemas["DraftInvoiceCreate"] = {
    id: args.id ?? null,
    customer_id: draft.customer_id,
    due_date: draft.due_date,
    currency: draft.currency ?? null,
    invoice_date: draft.invoice_date ?? null,
    lines: draft.lines.map((line) => ({
      item_code: line.item_code ?? null,
      designation: line.designation ?? null,
      quantity: line.quantity ?? "1",
      unit_price_ht: line.unit_price_ht ?? null,
      discount_percent: line.discount_percent ?? "0",
      tax_group: line.tax_group ?? null,
    })),
  };
  return write(() => api.http.POST("/api/v1/invoices", { body, headers: keyHeaders(args.idempotencyKey) }));
}

export function deleteDraftInvoice(
  api: ApiClient,
  args: { readonly id: string; readonly version?: number },
): Promise<WriteResult<null>> {
  return write(() =>
    api.http.DELETE("/api/v1/invoices/{invoice_id}", {
      params: { path: { invoice_id: args.id } },
      headers: args.version === undefined ? {} : ifMatchHeaders(args.version),
    }),
  );
}

/** Jamais d'`If-Match` : l'émission n'a pas de garde de version. */
export function issueInvoice(
  api: ApiClient,
  args: { readonly id: string; readonly idempotencyKey?: string },
): Promise<WriteResult<Invoice>> {
  return write(() =>
    api.http.POST("/api/v1/invoices/{invoice_id}/issue", {
      params: { path: { invoice_id: args.id } },
      headers: keyHeaders(args.idempotencyKey),
    }),
  );
}

export function createPayment(
  api: ApiClient,
  args: { readonly id?: string; readonly idempotencyKey: string; readonly payload: PaymentDraft },
): Promise<WriteResult<Payment>> {
  const draft = args.payload;
  const body: Schemas["PaymentCreate"] = {
    id: args.id ?? null,
    customer_id: draft.customer_id,
    amount: draft.amount,
    currency: draft.currency,
    method: draft.method,
    payment_date: draft.payment_date ?? null,
    reference: draft.reference ?? null,
    allocations: (draft.allocations ?? []).map((item) => ({ invoice_id: item.invoice_id, amount: item.amount })),
  };
  return write(() => api.http.POST("/api/v1/payments", { body, headers: idempotencyHeaders(args.idempotencyKey) }));
}

export function cancelPayment(
  api: ApiClient,
  args: { readonly id: string; readonly version: number; readonly idempotencyKey?: string },
): Promise<WriteResult<Payment>> {
  return write(() =>
    api.http.POST("/api/v1/payments/{payment_id}/cancel", {
      params: { path: { payment_id: args.id } },
      headers: { ...ifMatchHeaders(args.version), ...keyHeaders(args.idempotencyKey) },
    }),
  );
}
