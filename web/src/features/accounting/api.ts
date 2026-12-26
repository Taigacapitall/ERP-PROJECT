import type { ApiClient } from "@/api/client";
import { idempotencyHeaders } from "@/api/concurrency";
import { ApiProblem } from "@/api/problem";
import type { components, paths } from "@/api/schema";

type Schemas = components["schemas"];
export type Entry = Schemas["EntryOut"];
export type EntryItem = Schemas["EntryItem"];
export type Periods = Schemas["PeriodsOut"];
export type TrialBalance = Schemas["TrialBalanceOut"];
export type GeneralLedger = Schemas["GeneralLedgerOut"];
export type Statement = Schemas["StatementOut"];
export type NewEntry = paths["/api/v1/accounting/entries"]["post"]["requestBody"]["content"]["application/json"];
export type NewJournal = paths["/api/v1/accounting/journals"]["post"]["requestBody"]["content"]["application/json"];

export interface Range {
  readonly date_from: string;
  readonly date_to: string;
}

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new ApiProblem(0, "unexpected_response");
  return data;
}

const key = (value: string) => ({ headers: idempotencyHeaders(value) });

/** Les paramètres D3 ne sont pas décrits dans l'OpenAPI : ils sont écrits tels quels. */
function search(values: Record<string, string>) {
  return { querySerializer: () => new URLSearchParams(values).toString() };
}

export async function listEntries(api: ApiClient, cursor: string | null) {
  const options = search(cursor === null ? {} : { cursor });
  return required((await api.http.GET("/api/v1/accounting/entries", options)).data);
}

export async function listJournals(api: ApiClient) {
  return required((await api.http.GET("/api/v1/accounting/journals")).data).items;
}

export async function listAccounts(api: ApiClient, prefix: string, cursor: string | null) {
  const values: Record<string, string> = { limit: "100" };
  if (prefix !== "") values["filter[code][startswith]"] = prefix;
  if (cursor !== null) values.cursor = cursor;
  return required((await api.http.GET("/api/v1/accounting/accounts", search(values))).data);
}

export async function getPeriods(api: ApiClient) {
  return required((await api.http.GET("/api/v1/accounting/periods")).data);
}

export async function postEntry(api: ApiClient, body: NewEntry, idempotencyKey: string) {
  return required((await api.http.POST("/api/v1/accounting/entries", { body, ...key(idempotencyKey) })).data);
}

export async function reverseEntry(api: ApiClient, entryId: string, reason: string, idempotencyKey: string) {
  const options = { params: { path: { entry_id: entryId } }, body: { reason }, ...key(idempotencyKey) };
  return required((await api.http.POST("/api/v1/accounting/entries/{entry_id}/reverse", options)).data);
}

export async function createAccount(api: ApiClient, code: string, name: string) {
  await api.http.POST("/api/v1/accounting/accounts", { body: { code, name, reconcilable: false } });
}

export async function createJournal(api: ApiClient, body: NewJournal) {
  await api.http.POST("/api/v1/accounting/journals", { body });
}

export async function createYear(api: ApiClient, year: number) {
  await api.http.POST("/api/v1/accounting/fiscal-years", { body: { year } });
}

export async function lockUntil(api: ApiClient, until: string) {
  await api.http.POST("/api/v1/accounting/lock", { body: { until, confirm: until } });
}

export async function closeYear(api: ApiClient, code: string, idempotencyKey: string) {
  const options = { params: { path: { code } }, body: { confirm: code }, ...key(idempotencyKey) };
  await api.http.POST("/api/v1/accounting/fiscal-years/{code}/close", options);
}

export async function trialBalance(api: ApiClient, range: Range) {
  const options = { params: { query: { ...range } } };
  return required((await api.http.GET("/api/v1/accounting/reports/trial-balance", options)).data);
}

export async function generalLedger(api: ApiClient, range: Range, prefix: string) {
  const query = { ...range, ...(prefix === "" ? {} : { account_prefix: prefix }) };
  return required((await api.http.GET("/api/v1/accounting/reports/general-ledger", { params: { query } })).data);
}

export async function balanceSheet(api: ApiClient, asOf: string) {
  const options = { params: { query: { as_of: asOf } } };
  return required((await api.http.GET("/api/v1/accounting/reports/balance-sheet", options)).data);
}

export async function incomeStatement(api: ApiClient, range: Range) {
  const options = { params: { query: { ...range } } };
  return required((await api.http.GET("/api/v1/accounting/reports/income-statement", options)).data);
}

export type ExportName = "trial-balance" | "general-ledger" | "balance-sheet" | "income-statement" | "journal";

export async function exportReport(api: ApiClient, name: ExportName, range: Range, prefix: string): Promise<Blob> {
  const parseAs = "blob" as const;
  if (name === "balance-sheet") {
    const options = { params: { query: { as_of: range.date_to } }, parseAs };
    return required((await api.http.GET("/api/v1/accounting/exports/balance-sheet.xlsx", options)).data);
  }
  if (name === "general-ledger") {
    const query = { ...range, ...(prefix === "" ? {} : { account_prefix: prefix }) };
    const options = { params: { query }, parseAs };
    return required((await api.http.GET("/api/v1/accounting/exports/general-ledger.xlsx", options)).data);
  }
  const options = { params: { query: { ...range } }, parseAs };
  return required((await api.http.GET(`/api/v1/accounting/exports/${name}.xlsx`, options)).data);
}
