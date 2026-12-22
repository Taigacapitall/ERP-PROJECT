import { useQueries, type UseQueryResult } from "@tanstack/react-query";
import { useCallback } from "react";

import type { ApiClient } from "@/api/client";
import { useApi } from "@/app/api-context";

import { ventesKey } from "../keys";
import { useVentesAccess } from "./useVentesAccess";

/** Résultat d'un lot : les identifiants inconnus sont absents. Référence STABLE (fonction de module). */
export type FetchMany<T> = (api: ApiClient, ids: readonly string[]) => Promise<ReadonlyMap<string, T>>;

interface Waiting<T> {
  readonly id: string;
  readonly resolve: (value: T | null) => void;
  readonly reject: (error: unknown) => void;
}

const queues = new WeakMap<ApiClient, Map<string, unknown[]>>();

/** Regroupe en lots de `size` les demandes faites dans le même tour ; le cache reste tenu PAR identifiant. */
function load<T>(api: ApiClient, scope: string, size: number, fetchMany: FetchMany<T>, id: string): Promise<T | null> {
  const scopes = queues.get(api) ?? new Map<string, unknown[]>();
  queues.set(api, scopes);
  return new Promise<T | null>((resolve, reject) => {
    const queue = scopes.get(scope) as Waiting<T>[] | undefined;
    if (queue !== undefined) {
      queue.push({ id, resolve, reject });
      return;
    }
    const batch: Waiting<T>[] = [{ id, resolve, reject }];
    scopes.set(scope, batch);
    setTimeout(() => {
      scopes.delete(scope);
      for (let start = 0; start < batch.length; start += size) {
        const chunk = batch.slice(start, start + size);
        fetchMany(api, chunk.map((item) => item.id)).then(
          (found) => {
            chunk.forEach((item) => {
              item.resolve(found.get(item.id) ?? null);
            });
          },
          (error: unknown) => {
            chunk.forEach((item) => {
              item.reject(error);
            });
          },
        );
      }
    }, 0);
  });
}

export function useBatchedById<T>(
  resource: string,
  ids: readonly string[],
  size: number,
  fetchMany: FetchMany<T>,
): ReadonlyMap<string, T> {
  const api = useApi();
  const { entrepriseId } = useVentesAccess();
  const unique = [...new Set(ids.filter((id) => id !== ""))];
  const combine = useCallback((results: UseQueryResult<readonly [string, T | null]>[]) => {
    const map = new Map<string, T>();
    for (const result of results) {
      const value = result.data?.[1];
      if (result.data !== undefined && value !== null && value !== undefined) map.set(result.data[0], value);
    }
    return map;
  }, []);
  return useQueries({
    queries: unique.map((id) => ({
      queryKey: ventesKey(entrepriseId, resource, id),
      queryFn: async () =>
        [id, await load(api, `${entrepriseId}/${resource}`, size, fetchMany, id)] as const,
    })),
    combine,
  });
}
