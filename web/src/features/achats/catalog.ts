import { useQuery } from "@tanstack/react-query";

import { useApi } from "@/app/api-context";

import { getCatalog } from "./api";
import { usePurchasing } from "./hooks";

/** Articles du stock, entrepôt de réception et choix de TVA. Rafraîchi après chaque écriture Achats. */
export function useCatalog() {
  const api = useApi();
  const { entrepriseId } = usePurchasing();
  return useQuery({ queryKey: ["achats", entrepriseId, "catalog"], queryFn: () => getCatalog(api) });
}
