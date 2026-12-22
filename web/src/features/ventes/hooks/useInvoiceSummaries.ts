import { invoiceSummaries, type InvoiceSummary } from "../api";
import { useBatchedById, type FetchMany } from "./useBatchedById";

export const SUMMARY_BATCH = 50;

const fetchSummaries: FetchMany<InvoiceSummary> = async (api, ids) => {
  const items = await invoiceSummaries(api, ids);
  return new Map(items.map((item) => [item.id, item]));
};

/** Après une écriture, invalider `ventesKey(entrepriseId, "invoice-summary")`. */
export function useInvoiceSummaries(ids: readonly string[]): ReadonlyMap<string, InvoiceSummary> {
  return useBatchedById("invoice-summary", ids, SUMMARY_BATCH, fetchSummaries);
}
