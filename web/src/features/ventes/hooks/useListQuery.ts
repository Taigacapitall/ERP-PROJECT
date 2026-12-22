import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";

import type { ApiClient } from "@/api/client";
import { ApiProblem } from "@/api/problem";
import { useApi } from "@/app/api-context";
import type { QueryChange } from "@/components/data-table";

import type { ListParams } from "../api";
import { ventesKey } from "../keys";
import { useVentesAccess } from "./useVentesAccess";

export interface ListPage<Item> {
  readonly items: readonly Item[];
  readonly next_cursor: string | null;
  readonly has_more: boolean;
}

export interface ListQueryConfig<Row, Item> {
  /** Nom court, partie de la clé de cache. */
  readonly resource: string;
  readonly fetchPage: (api: ApiClient, params: ListParams, signal: AbortSignal) => Promise<ListPage<Item>>;
  /** STABLE (fonction de module ou `useCallback`). */
  readonly toRow: (item: Item) => Row;
  /** Filtres fixes de l'écran, ajoutés à chaque requête. */
  readonly baseParams?: ListParams;
}

export interface ListQueryResult<Row> {
  readonly rows: readonly Row[];
  readonly loading: boolean;
  readonly error: ApiProblem | null;
  readonly hasMore: boolean;
  readonly cursor: string | null;
  readonly loadMore: () => void;
  readonly onQueryChange: (change: QueryChange) => void;
  readonly reload: () => void;
  readonly ready: boolean;
}

/** Forme des paramètres de la grille : paires ; la forme objet `{ name | key, value }` est tolérée. */
function toPairs(params: unknown): ListParams {
  if (!Array.isArray(params)) return [];
  return (params as readonly unknown[]).map((entry) => {
    if (Array.isArray(entry)) return [String(entry[0]), String(entry[1])] as const;
    const item = entry as { readonly name?: string; readonly key?: string; readonly value?: unknown };
    return [String(item.name ?? item.key), String(item.value)] as const;
  });
}

interface Asked {
  readonly entrepriseId: string;
  readonly params: ListParams;
}

const NONE: ListParams = [];

export function useListQuery<Row, Item>(config: ListQueryConfig<Row, Item>): ListQueryResult<Row> {
  const { resource, fetchPage, toRow, baseParams = NONE } = config;
  const api = useApi();
  const queryClient = useQueryClient();
  const { entrepriseId } = useVentesAccess();
  const [asked, setAsked] = useState<Asked | null>(null);
  // Une demande faite pour une autre entreprise ne compte pas : on attend le prochain `onQueryChange`.
  const ready = asked !== null && asked.entrepriseId === entrepriseId;
  const params: ListParams = ready ? [...baseParams, ...asked.params] : NONE;
  const queryKey = ventesKey(entrepriseId, resource, params);

  const query = useInfiniteQuery({
    queryKey,
    enabled: ready,
    // Rien n'est gardé après un changement de tri ou de filtre : on repart à la page 1.
    gcTime: 0,
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) =>
      fetchPage(api, pageParam === null ? params : [...params, ["cursor", pageParam]], signal),
    getNextPageParam: (last) => (last.has_more ? last.next_cursor : undefined),
  });

  const rows = useMemo(
    () => (query.data?.pages ?? []).flatMap((page) => page.items).map(toRow),
    [query.data, toRow],
  );
  const last = query.data?.pages.at(-1);
  const { fetchNextPage, hasNextPage } = query;

  const onQueryChange = useCallback(
    (change: QueryChange) => {
      setAsked({ entrepriseId, params: toPairs(change.params) });
    },
    [entrepriseId],
  );
  const loadMore = useCallback(() => {
    // `cancelRefetch: false` : des appels répétés pendant le chargement partagent la même requête.
    if (hasNextPage) void fetchNextPage({ cancelRefetch: false });
  }, [fetchNextPage, hasNextPage]);

  return {
    rows,
    loading: !ready || query.isFetching,
    error:
      query.error === null
        ? null
        : query.error instanceof ApiProblem
          ? query.error
          : new ApiProblem(0, "unexpected_response"),
    hasMore: hasNextPage,
    cursor: last?.next_cursor ?? null,
    loadMore,
    onQueryChange,
    reload: () => {
      void queryClient.resetQueries({ queryKey, exact: true });
    },
    ready,
  };
}
