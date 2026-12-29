import {
  LIST_ORDER,
  LISTS,
  MAX_ROWS,
  SCHEMA,
  parseState,
  type CachedRow,
  type CacheState,
  type ListName,
  type ListState,
  type Owner,
  type RefName,
  type Scope,
  type SessionInfo,
} from "./model";
import type { LocalStore } from "./store";

export interface SyncChanges {
  readonly upserts: readonly { readonly list: ListName; readonly row: CachedRow }[];
  readonly removals: readonly { readonly list: ListName; readonly id: string }[];
  readonly cursor: string | null;
  readonly caughtUp: boolean;
  readonly derivedStale: boolean;
  /** J5 : une ligne inconnue a été ignorée pendant le parcours initial. */
  readonly skipped?: boolean;
}

export interface CacheOptions {
  readonly now?: () => number;
  readonly newEpoch?: () => string;
}

function owns(state: CacheState, owner: Owner): boolean {
  return state.scope.userId === owner.userId && state.scope.companyId === owner.companyId;
}

function capped(list: ListName, rows: Iterable<CachedRow>): CachedRow[] {
  const sign = LIST_ORDER[list] === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => sign * a.sort.localeCompare(b.sort) || a.id.localeCompare(b.id)).slice(0, MAX_ROWS);
}

/** Une version plus ancienne (réponse tardive) ne remplace jamais une plus récente. */
function merge(list: ListName, current: readonly CachedRow[], incoming: readonly CachedRow[]): CachedRow[] {
  const byId = new Map(current.map((row) => [row.id, row]));
  for (const row of incoming) {
    const known = byId.get(row.id);
    if (known === undefined || row.version >= known.version) byId.set(row.id, row);
  }
  return capped(list, byId.values());
}

const EMPTY_REFS = { summaries: {}, customerNames: {}, invoiceNumbers: {} };

/**
 * Cache hors ligne. Aucune méthode ne lève : un stockage absent, plein ou corrompu laisse l'application
 * fonctionner en ligne comme avant. Les opérations sont exécutées dans l'ordre des appels.
 */
export function createOfflineCache(store: LocalStore, options: CacheOptions = {}) {
  const now = options.now ?? Date.now;
  let counter = 0;
  const newEpoch = options.newEpoch ?? (() => `${String(now())}-${String(++counter)}-${Math.random().toString(36).slice(2, 8)}`);
  let queue: Promise<unknown> = Promise.resolve();

  function serial<T>(task: () => Promise<T>): Promise<T> {
    const run = queue.then(task, task);
    queue = run.catch(() => undefined);
    return run;
  }

  /** `change` rend le nouvel état, ou `undefined` pour REFUSER l'écriture (l'état reste tel quel). */
  function mutate(change: (state: CacheState | null) => CacheState | null | undefined): Promise<boolean> {
    return serial(async () => {
      let applied = false;
      try {
        await store.update((current) => {
          const state = parseState(current);
          const next = change(state);
          applied = next !== undefined;
          return next === undefined ? state : next;
        });
        return applied;
      } catch {
        return false;
      }
    });
  }

  function mutateOwned(owner: Owner, change: (state: CacheState) => CacheState | undefined): Promise<boolean> {
    return mutate((state) => (state !== null && owns(state, owner) ? change(state) : undefined));
  }

  function mutateEpoch(epoch: string, change: (state: CacheState) => CacheState): Promise<boolean> {
    return mutate((state) => (state?.epoch === epoch ? change(state) : undefined));
  }

  return {
    read(): Promise<CacheState | null> {
      return serial(async () => {
        try {
          return parseState(await store.read());
        } catch {
          return null;
        }
      });
    },

    /** Après un contrôle en ligne réussi. Autre utilisateur, entreprise ou droits : tout est vidé. */
    open(scope: Scope, info: SessionInfo): Promise<boolean> {
      return mutate((state) => {
        const snapshot = { ...info, verifiedAt: now(), navigation: null as unknown };
        if (state !== null && owns(state, scope) && state.scope.rights === scope.rights) {
          return { ...state, snapshot: { ...snapshot, navigation: state.snapshot.navigation } };
        }
        return { schema: SCHEMA, epoch: newEpoch(), scope, snapshot, lists: {}, refs: EMPTY_REFS, cursor: null, caughtUp: false, derivedStale: false };
      });
    },

    wipe(): Promise<void> {
      return serial(async () => {
        try {
          await store.update(() => null);
        } catch {
          await store.destroy().catch(() => undefined);
        }
      });
    },

    setNavigation(owner: Owner, navigation: unknown): Promise<boolean> {
      return mutateOwned(owner, (state) => ({ ...state, snapshot: { ...state.snapshot, navigation } }));
    },

    /** `complete` : ces lignes sont TOUTE la liste (sans filtre ni page suivante), elles la remplacent. */
    record(owner: Owner, list: ListName, rows: readonly CachedRow[], complete: boolean): Promise<boolean> {
      return mutateOwned(owner, (state) => {
        const previous = state.lists[list];
        const next: ListState = {
          rows: complete ? capped(list, rows) : merge(list, previous?.rows ?? [], rows),
          updatedAt: now(),
        };
        return { ...state, lists: { ...state.lists, [list]: next } };
      });
    },

    recordRefs(owner: Owner, name: RefName, entries: Readonly<Record<string, unknown>>): Promise<boolean> {
      return mutateOwned(owner, (state) => {
        // Bornées comme les listes : les références les plus anciennes sortent d'abord.
        const merged = Object.fromEntries(Object.entries({ ...state.refs[name], ...entries }).slice(-2 * MAX_ROWS));
        return { ...state, refs: { ...state.refs, [name]: merged } };
      });
    },

    /** Lignes ET curseur dans la même écriture : le curseur n'avance jamais seul (H-6). */
    applySync(epoch: string, changes: SyncChanges): Promise<boolean> {
      return mutateEpoch(epoch, (state) => {
        const lists = { ...state.lists };
        for (const list of LISTS) {
          const current = lists[list];
          if (current === undefined) continue;
          const removed = new Set(changes.removals.filter((item) => item.list === list).map((item) => item.id));
          const added = changes.upserts.filter((item) => item.list === list).map((item) => item.row);
          const rows = merge(list, current.rows.filter((row) => !removed.has(row.id)), added);
          // Les impayés ne suivent pas le flux : leur date change seulement à leur relecture.
          const fresh = changes.caughtUp && list !== "unpaid";
          lists[list] = { rows, updatedAt: fresh ? now() : current.updatedAt };
        }
        return {
          ...state,
          lists,
          cursor: changes.cursor,
          caughtUp: changes.caughtUp,
          // Écrit avec le curseur : une coupure ne fait pas oublier la ligne ignorée (ADR-058).
          refill: state.refill === true || changes.skipped === true,
          derivedStale: state.derivedStale || changes.derivedStale,
        };
      });
    },

    /** J5 : remplace d'un bloc les listes relues sur le serveur (rattrapage, contrôle d'intégrité). */
    applyRefill(epoch: string, lists: Partial<Record<ListName, readonly CachedRow[]>>): Promise<boolean> {
      return mutateEpoch(epoch, (state) => {
        const next = { ...state.lists };
        for (const list of LISTS) {
          const rows = lists[list];
          if (rows !== undefined && next[list] !== undefined) next[list] = { rows: capped(list, rows), updatedAt: now() };
        }
        return { ...state, lists: next, refill: false, derivedStale: true };
      });
    },

    /** Impayés et soldes relus en bloc. */
    applyDerived(epoch: string, unpaid: readonly CachedRow[] | null, summaries: Readonly<Record<string, unknown>> | null): Promise<boolean> {
      return mutateEpoch(epoch, (state) => ({
        ...state,
        lists: unpaid === null ? state.lists : { ...state.lists, unpaid: { rows: capped("unpaid", unpaid), updatedAt: now() } },
        refs: summaries === null ? state.refs : { ...state.refs, summaries },
        derivedStale: false,
      }));
    },

    /** 410 `cursor_expired` : vider les données et repartir de zéro ; la session reste. */
    reset(epoch: string, lists: Partial<Record<ListName, readonly CachedRow[]>>): Promise<boolean> {
      return mutateEpoch(epoch, (state) => ({
        ...state,
        lists: Object.fromEntries(
          LISTS.flatMap((list) => {
            const rows = lists[list];
            return rows === undefined ? [] : [[list, { rows: capped(list, rows), updatedAt: now() }] as const];
          }),
        ),
        refs: EMPTY_REFS,
        cursor: null,
        caughtUp: false,
        derivedStale: true,
      }));
    },
  };
}

export type OfflineCache = ReturnType<typeof createOfflineCache>;
