import type { InfiniteData, QueryClient } from "@tanstack/react-query";
import type { TFunction } from "i18next";

import type { ApiClient } from "@/api/client";
import { versionFromEtag } from "@/api/concurrency";
import type { ApiProblem } from "@/api/problem";
import type { CommitOutcome, RowChange, RowOutcome } from "@/components/data-table";
import { translateError } from "@/i18n/apiErrors";

import { patchCustomer, type Customer, type CustomerListItem, type CustomerPatch } from "../api";
import type { ListPage } from "../hooks/useListQuery";
import { ventesKey } from "../keys";

export const EDITABLE_FIELDS = ["name", "nif", "rccm", "address"] as const;

/** Remplace le client dans les pages en cache ; la version vient de l'ETag de la réponse. */
export function putCustomer(queryClient: QueryClient, entrepriseId: string, customer: Customer, etag: string | null): void {
  const version = versionFromEtag(etag);
  queryClient.setQueriesData<InfiniteData<ListPage<CustomerListItem>>>(
    { queryKey: ventesKey(entrepriseId, "customers") },
    (data) =>
      data === undefined
        ? data
        : {
            ...data,
            pages: data.pages.map((page) => ({
              ...page,
              items: page.items.map((item) =>
                item.partner.id !== customer.partner.id
                  ? item
                  : { ...item, ...customer, ...(version === null || etag === null ? {} : { version, etag }) },
              ),
            })),
          },
  );
}

/** Colonne visée par la première erreur de champ (`pointer` : dernier segment). */
function columnOf(problem: ApiProblem): string | undefined {
  for (const error of problem.fieldErrors) {
    const last = error.pointer.split("/").at(-1);
    const column = EDITABLE_FIELDS.find((field) => field === last);
    if (column !== undefined) return column;
  }
  return undefined;
}

function toPatch(values: RowChange["values"]): CustomerPatch {
  const patch: { -readonly [K in keyof CustomerPatch]: CustomerPatch[K] } = {};
  for (const field of EDITABLE_FIELDS) {
    const value = values[field];
    if (value !== undefined && value !== null) patch[field] = value;
  }
  return patch;
}

export interface CommitContext {
  readonly api: ApiClient;
  readonly queryClient: QueryClient;
  readonly entrepriseId: string;
  readonly t: TFunction;
}

/** UN `PATCH` par ligne avec `If-Match` ; le cache est à jour AVANT la résolution (E7c). */
export async function commitCustomers(context: CommitContext, changes: readonly RowChange[]): Promise<CommitOutcome> {
  const { api, queryClient, entrepriseId, t } = context;
  const outcomes: RowOutcome[] = [];
  for (const change of changes) {
    const rowId = change.rowId;
    const result = await patchCustomer(api, { id: rowId, version: Number(change.version), payload: toPatch(change.values) });
    if (result.ok) {
      putCustomer(queryClient, entrepriseId, result.data, result.etag);
      outcomes.push({ rowId, status: "ok" });
    } else if (result.problem.status === 412) {
      outcomes.push({ rowId, status: "stale" });
    } else if (result.problem.status === 0) {
      outcomes.push({ rowId, status: "network" });
    } else {
      const columnId = columnOf(result.problem);
      outcomes.push({
        rowId,
        status: "rejected",
        message: translateError(result.problem, t).message,
        ...(columnId === undefined ? {} : { columnId }),
      });
    }
  }
  return outcomes;
}
