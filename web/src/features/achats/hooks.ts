import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";

import type { ApiClient } from "@/api/client";
import { useApi } from "@/app/api-context";
import { useSession } from "@/features/auth/session/context";

export function usePurchasing() {
  const session = useSession();
  const me = session.status === "authenticated" ? session.me : null;
  const readOnly = me?.abonnement?.lecture_seule === true;
  const can = (permission: string) => !readOnly && (me?.permissions.includes(permission) ?? false);
  return {
    entrepriseId: me?.entreprise?.id ?? "",
    canCreate: can("achats.create"),
    canApprove: can("achats.approve"),
    canReceive: can("achats.receive"),
    canAdmin: can("achats.admin"),
  };
}

interface Listing<T> {
  readonly items: readonly T[];
  readonly next_cursor: string | null;
}

/** Liste paginée par curseur, clé toujours préfixée par l'entreprise de la session. */
export function usePages<T>(name: string, fetch: (api: ApiClient, cursor: string | null) => Promise<Listing<T>>) {
  const api = useApi();
  const { entrepriseId } = usePurchasing();
  const query = useInfiniteQuery({
    queryKey: ["achats", entrepriseId, name],
    queryFn: ({ pageParam }) => fetch(api, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
  return { ...query, rows: query.data?.pages.flatMap((page) => page.items) ?? [] };
}

export function useWrite<V>(write: (value: V) => Promise<void>, done?: () => void) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: write,
    onSuccess: () => done?.(),
    onSettled: () => client.invalidateQueries({ queryKey: ["achats"] }),
  });
}

export const today = () => new Date().toISOString().slice(0, 10);
export const decimal = (value: string) => value.trim().replace(",", ".");
