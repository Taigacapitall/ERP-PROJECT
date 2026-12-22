import { listCustomers } from "../api";
import { useBatchedById, type FetchMany } from "./useBatchedById";

/** 12 UUID : le paramètre reste sous la limite serveur de 500 caractères (C-3). */
export const CUSTOMER_BATCH = 12;

const fetchNames: FetchMany<string> = async (api, ids) => {
  const page = await listCustomers(api, [
    ["filter[id][in]", ids.join(",")],
    ["limit", String(CUSTOMER_BATCH)],
  ]);
  return new Map(page.items.map((item) => [item.partner.id, item.partner.name]));
};

export function useCustomerNames(ids: readonly string[]): ReadonlyMap<string, string> {
  return useBatchedById("customer-name", ids, CUSTOMER_BATCH, fetchNames);
}
