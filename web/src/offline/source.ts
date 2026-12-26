// Accès à l'API pour la synchronisation : D7 puis relecture par `href`. Lectures seules.
import type { CachedRow, ChangeEntry, ListName, SyncSource } from "@vorpal/offline-core";
import { MAX_ROWS } from "@vorpal/offline-core";

import type { ApiClient } from "@/api/client";
import { ApiProblem } from "@/api/problem";
import { invoiceSummaries, listCustomers, listInvoices, listPayments, listUnpaid, type ListParams } from "@/features/ventes/api";

import { toCachedRow } from "./rows";

const PAGE = 200;
const SUMMARY_BATCH = 50;
const HREF = /^\/api\/v1\/(customers|invoices|payments)\/[^/?#]+$/;

interface Page {
  readonly items: readonly unknown[];
  readonly next_cursor: string | null;
  readonly has_more: boolean;
}

const LIST_READERS: Readonly<Record<ListName, { readonly sort: string; readonly read: (api: ApiClient, params: ListParams) => Promise<Page> }>> = {
  customers: { sort: "-updated_at", read: listCustomers },
  invoices: { sort: "-invoice_date", read: listInvoices },
  payments: { sort: "-payment_date", read: listPayments },
  unpaid: { sort: "due_date", read: listUnpaid },
};

async function readEntity(api: ApiClient, entry: ChangeEntry): Promise<CachedRow | null> {
  const kind = HREF.exec(entry.href)?.[1] as "customers" | "invoices" | "payments" | undefined;
  if (kind === undefined) throw new ApiProblem(200, "unexpected_response");
  try {
    // Le chemin vient du serveur ; il est vérifié ci-dessus, le type est celui d'une route de lecture.
    const { data, response } = await api.http.GET(entry.href as "/api/v1/customers");
    const body = data as unknown as Record<string, unknown> | undefined;
    if (body === undefined) throw new ApiProblem(200, "unexpected_response");
    const entity = kind === "invoices" ? (body.invoice as Record<string, unknown>) : body;
    const stamp = { version: entry.version, updated_at: entry.updated_at, etag: response.headers.get("ETag") ?? "" };
    return toCachedRow(kind, { ...entity, ...stamp });
  } catch (error) {
    if (error instanceof ApiProblem && error.status === 404) return null;
    throw error;
  }
}

export function createSyncSource(api: ApiClient): SyncSource {
  return {
    async changes(cursor) {
      const query = cursor === null ? { limit: PAGE } : { since: cursor, limit: PAGE };
      const { data } = await api.http.GET("/api/v1/changes", { params: { query } });
      if (data === undefined) throw new ApiProblem(200, "unexpected_response");
      return data;
    },
    read: (entry) => readEntity(api, entry),
    isExpiredCursor: (error) => error instanceof ApiProblem && (error.code === "cursor_expired" || error.code === "invalid_cursor"),
    async fetchList(list) {
      const { sort, read } = LIST_READERS[list];
      const rows: CachedRow[] = [];
      let cursor: string | null = null;
      do {
        const params: ListParams = [["limit", String(PAGE)], ["sort", sort], ...(cursor === null ? [] : [["cursor", cursor] as const])];
        const page: Page = await read(api, params);
        rows.push(...page.items.map((item) => toCachedRow(list, item)));
        cursor = page.has_more ? page.next_cursor : null;
      } while (cursor !== null && rows.length < MAX_ROWS);
      return rows;
    },
    async summaries(ids) {
      const found: Record<string, unknown> = {};
      for (let start = 0; start < ids.length; start += SUMMARY_BATCH) {
        for (const item of await invoiceSummaries(api, ids.slice(start, start + SUMMARY_BATCH))) found[item.id] = item;
      }
      return found;
    },
  };
}
