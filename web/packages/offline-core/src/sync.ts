import type { OfflineCache } from "./cache";
import { LISTS, type CachedRow, type CacheState, type ListName, type Owner } from "./model";

export interface ChangeEntry {
  readonly entity_type: string;
  readonly id: string;
  readonly op: string;
  readonly version: number;
  readonly updated_at: string;
  readonly href: string;
}

export interface ChangePage {
  readonly items: readonly ChangeEntry[];
  readonly next_cursor: string | null;
  readonly has_more: boolean;
}

export interface SyncSource {
  changes(cursor: string | null): Promise<ChangePage>;
  /** Relecture par `href`. `null` : l'entité n'existe plus. Toute autre panne est levée. */
  read(entry: ChangeEntry): Promise<CachedRow | null>;
  /** Curseur à abandonner (410 `cursor_expired`, curseur invalide). */
  isExpiredCursor(error: unknown): boolean;
  /** Les lignes récentes d'une liste, relues depuis le début. */
  fetchList(list: ListName): Promise<readonly CachedRow[]>;
  summaries(invoiceIds: readonly string[]): Promise<Readonly<Record<string, unknown>>>;
}

export type SyncResult = "done" | "partial" | "skipped" | "stopped" | "failed";

const TRACKED: Readonly<Record<string, ListName>> = { customer: "customers", invoice: "invoices", payment: "payments" };

function loadedLists(state: CacheState): ListName[] {
  return LISTS.filter((list) => state.lists[list] !== undefined);
}

/** Traite une page du flux : suppressions appliquées, relecture des seules lignes utiles. */
async function applyPage(cache: OfflineCache, source: SyncSource, state: CacheState, page: ChangePage): Promise<boolean> {
  const last = new Map<string, ChangeEntry>();
  for (const entry of page.items) last.set(`${entry.entity_type}/${entry.id}`, entry);

  const upserts: { list: ListName; row: CachedRow }[] = [];
  const removals: { list: ListName; id: string }[] = [];
  let derivedStale = false;
  let skipped = false;
  for (const entry of last.values()) {
    const list = TRACKED[entry.entity_type];
    if (list === undefined) continue;
    derivedStale = true;
    const remove = () => {
      removals.push({ list, id: entry.id });
      if (list === "invoices") removals.push({ list: "unpaid", id: entry.id });
    };
    if (entry.op === "delete") {
      remove();
      continue;
    }
    const rows = state.lists[list]?.rows;
    if (rows === undefined) continue;
    const known = rows.find((row) => row.id === entry.id);
    // Premier parcours : le flux rejoue tout l'existant ; on ne relit que ce qui est déjà en cache.
    if (known === undefined && !state.caughtUp) {
      // Peut être une création récente : la liste sera relue une fois le flux rattrapé.
      skipped = true;
      continue;
    }
    if (known !== undefined && known.version >= entry.version) continue;
    const row = await source.read(entry);
    if (row === null) remove();
    else upserts.push({ list, row });
  }
  return cache.applySync(state.epoch, {
    upserts,
    removals,
    cursor: page.next_cursor ?? state.cursor,
    caughtUp: state.caughtUp || !page.has_more,
    derivedStale,
    skipped,
  });
}

async function refreshDerived(cache: OfflineCache, source: SyncSource, state: CacheState): Promise<boolean> {
  const unpaid = state.lists.unpaid === undefined ? null : await source.fetchList("unpaid");
  const invoices = state.lists.invoices?.rows;
  const summaries = invoices === undefined ? null : await source.summaries(invoices.map((row) => row.id));
  return cache.applyDerived(state.epoch, unpaid, summaries);
}

/**
 * D7 puis relecture par `href` (H-6). Une panne arrête sans avancer le curseur de la page en cours ;
 * le prochain passage reprend du dernier curseur écrit.
 */
export async function synchronize(
  cache: OfflineCache,
  source: SyncSource,
  owner: Owner,
  maxPages = 50,
): Promise<SyncResult> {
  const mine = (state: CacheState | null): state is CacheState =>
    state !== null && state.scope.userId === owner.userId && state.scope.companyId === owner.companyId;
  try {
    let restarted = false;
    let pages = 0;
    let more = true;
    while (more && pages < maxPages) {
      const state = await cache.read();
      if (!mine(state) || loadedLists(state).length === 0) return "skipped";
      let page: ChangePage;
      try {
        page = await source.changes(state.cursor);
      } catch (error) {
        if (restarted || !source.isExpiredCursor(error)) throw error;
        restarted = true;
        // Vider d'abord : si la relecture échoue, il ne reste aucune ligne peut-être supprimée.
        const names = loadedLists(state);
        if (!(await cache.reset(state.epoch, Object.fromEntries(names.map((name) => [name, []]))))) return "stopped";
        const fresh: Partial<Record<ListName, readonly CachedRow[]>> = {};
        for (const name of names) fresh[name] = await source.fetchList(name);
        if (!(await cache.reset(state.epoch, fresh))) return "stopped";
        continue;
      }
      if (!(await applyPage(cache, source, state, page))) return "stopped";
      more = page.has_more;
      pages += 1;
    }
    let after = await cache.read();
    if (!mine(after)) return "stopped";
    if (!more && after.refill === true) {
      const fresh: Partial<Record<ListName, readonly CachedRow[]>> = {};
      for (const name of loadedLists(after)) fresh[name] = await source.fetchList(name);
      if (!(await cache.applyRefill(after.epoch, fresh))) return "stopped";
      after = await cache.read();
      if (!mine(after)) return "stopped";
    }
    if (after.derivedStale && !(await refreshDerived(cache, source, after))) return "stopped";
    return more ? "partial" : "done";
  } catch {
    return "failed";
  }
}
