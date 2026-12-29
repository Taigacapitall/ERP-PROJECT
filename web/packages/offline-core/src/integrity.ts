// J5 : contrôle d'intégrité du cache contre le serveur. Ne touche jamais la file d'écriture.
import type { OfflineCache } from "./cache";
import { LISTS, type CachedRow, type ListName, type Owner } from "./model";
import { synchronize, type SyncSource } from "./sync";

export interface Difference {
  readonly list: ListName;
  /** Sur le serveur, absents de l'appareil. */
  readonly missing: readonly string[];
  /** Sur l'appareil, absents de la liste du serveur. */
  readonly extra: readonly string[];
  /** Présents des deux côtés avec des versions différentes. */
  readonly outdated: readonly string[];
}

export interface IntegrityReport {
  readonly status: "clean" | "repaired" | "skipped" | "failed";
  readonly differences: readonly Difference[];
}

/** Synchronise, relit les listes chargées, compare identifiants et versions, puis répare d'un bloc. */
export async function checkIntegrity(cache: OfflineCache, source: SyncSource, owner: Owner): Promise<IntegrityReport> {
  const report = (status: IntegrityReport["status"], differences: readonly Difference[] = []): IntegrityReport => ({ status, differences });
  const synced = await synchronize(cache, source, owner);
  if (synced !== "done") return report(synced === "skipped" ? "skipped" : "failed");
  try {
    const state = await cache.read();
    if (state === null || state.scope.userId !== owner.userId || state.scope.companyId !== owner.companyId) return report("skipped");
    const fresh: Partial<Record<ListName, readonly CachedRow[]>> = {};
    const differences: Difference[] = [];
    for (const list of LISTS) {
      const local = state.lists[list]?.rows;
      if (local === undefined) continue;
      const remote = await source.fetchList(list);
      fresh[list] = remote;
      const here = new Map(local.map((row) => [row.id, row.version]));
      const there = new Set(remote.map((row) => row.id));
      const missing = remote.filter((row) => !here.has(row.id)).map((row) => row.id);
      const extra = local.filter((row) => !there.has(row.id)).map((row) => row.id);
      const outdated = remote.filter((row) => here.has(row.id) && here.get(row.id) !== row.version).map((row) => row.id);
      if (missing.length + extra.length + outdated.length > 0) differences.push({ list, missing, extra, outdated });
    }
    if (differences.length === 0) return report("clean");
    return (await cache.applyRefill(state.epoch, fresh)) ? report("repaired", differences) : report("failed", differences);
  } catch {
    return report("failed");
  }
}
