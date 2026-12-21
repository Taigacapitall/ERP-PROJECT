// Implémentation locale du stockage (E7d) : `localStorage` pour la mise en page, `sessionStorage` (par défaut) pour
// les vues nommées. Le seul fichier de `views/` qui touche au navigateur. Clés isolées par (entreprise, utilisateur,
// table) ; l'accès au stockage est protégé : interdit, plein ou absent, la table reste utilisable.
import type { ColumnLayout } from "../columns/types";

import {
  MAX_STORED_BYTES,
  VIEW_SCHEMA_VERSION,
  type Loaded,
  type Retention,
  type StoreProblem,
  type UserScope,
  type ViewScope,
  type ViewStore,
  type ViewsDocument,
} from "./types";

export interface StorageLike {
  readonly length: number;
  key(index: number): string | null;
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

export interface LocalViewStoreOptions {
  /** `session` par défaut (E7d-5). */
  readonly retention?: Retention;
  /** Fournisseurs paresseux (l'accès à `window.localStorage` peut lever une exception) ; remplaçables en test. */
  readonly persistent?: () => StorageLike | null;
  readonly session?: () => StorageLike | null;
}

export const STORAGE_PREFIX = "vorpal.table";
const LAYOUT_KIND = "layout.v1";
const VIEWS_KIND = "views.v1";

const part = (value: string) => encodeURIComponent(value);
const keyFor = (kind: string, scope: ViewScope) => `${STORAGE_PREFIX}.${kind}:${part(scope.entreprise)}:${part(scope.utilisateur)}:${part(scope.table)}`;
const userPrefix = (kind: string, who: UserScope) => `${STORAGE_PREFIX}.${kind}:${part(who.entreprise)}:${part(who.utilisateur)}:`;

const browser = (name: "localStorage" | "sessionStorage"): StorageLike | null => {
  try {
    return typeof window === "undefined" ? null : window[name];
  } catch {
    return null;
  }
};

function isQuota(error: unknown): boolean {
  return error instanceof DOMException && (error.name === "QuotaExceededError" || error.name === "NS_ERROR_DOM_QUOTA_REACHED");
}

const byteLength = (text: string): number => new TextEncoder().encode(text).length;

function read(storage: StorageLike | null, key: string): Loaded {
  if (storage === null) return { data: undefined, problem: "unavailable" };
  let text: string | null;
  try {
    text = storage.getItem(key);
  } catch {
    return { data: undefined, problem: "unavailable" };
  }
  if (text === null) return { data: undefined, problem: null };
  // Un document trop gros n'est même pas analysé (longueur en unités UTF-16 <= octets : le contrôle est sûr).
  if (text.length > MAX_STORED_BYTES) return { data: undefined, problem: "too_large" };
  try {
    return { data: JSON.parse(text) as unknown, problem: null };
  } catch {
    return { data: undefined, problem: "unreadable" };
  }
}

function write(storage: StorageLike | null, key: string, value: unknown): StoreProblem | null {
  if (storage === null) return "unavailable";
  const text = JSON.stringify(value);
  if (byteLength(text) > MAX_STORED_BYTES) return "too_large";
  try {
    storage.setItem(key, text);
    return null;
  } catch (error) {
    return isQuota(error) ? "quota" : "unavailable";
  }
}

function removeWithPrefix(storage: StorageLike | null, prefix: string): void {
  if (storage === null) return;
  try {
    const doomed: string[] = [];
    for (let index = 0; index < storage.length; index += 1) {
      const key = storage.key(index);
      if (key !== null && key.startsWith(prefix)) doomed.push(key);
    }
    for (const key of doomed) storage.removeItem(key);
  } catch {
    // Stockage devenu inaccessible : rien de plus à faire.
  }
}

export function createLocalViewStore(options: LocalViewStoreOptions = {}): ViewStore {
  const retention = options.retention ?? "session";
  const persistent = options.persistent ?? (() => browser("localStorage"));
  const session = options.session ?? (() => browser("sessionStorage"));
  const viewsArea = () => (retention === "session" ? session() : persistent());
  return {
    retention,
    loadLayout(scope) {
      const loaded = read(persistent(), keyFor(LAYOUT_KIND, scope));
      const data = loaded.data;
      if (typeof data !== "object" || data === null || Array.isArray(data)) return Promise.resolve(data === undefined ? loaded : { data: undefined, problem: "unreadable" });
      const record = data as Readonly<Record<string, unknown>>;
      return Promise.resolve(record.v === VIEW_SCHEMA_VERSION ? { data: record.columns, problem: null } : { data: undefined, problem: "unknown_version" });
    },
    saveLayout(scope: ViewScope, layout: ColumnLayout) {
      return Promise.resolve(write(persistent(), keyFor(LAYOUT_KIND, scope), { v: VIEW_SCHEMA_VERSION, columns: layout }));
    },
    loadViews(scope) {
      return Promise.resolve(read(viewsArea(), keyFor(VIEWS_KIND, scope)));
    },
    saveViews(scope: ViewScope, list: ViewsDocument) {
      return Promise.resolve(write(viewsArea(), keyFor(VIEWS_KIND, scope), { v: VIEW_SCHEMA_VERSION, views: list.views, defaultId: list.defaultId }));
    },
    clear(who) {
      // Les deux zones : un changement de politique de rétention ne doit laisser aucune vue derrière lui.
      removeWithPrefix(session(), userPrefix(VIEWS_KIND, who));
      removeWithPrefix(persistent(), userPrefix(VIEWS_KIND, who));
      return Promise.resolve();
    },
  };
}

/** Stockage partagé par défaut : vues nommées limitées à la session. */
export const sessionViewStore: ViewStore = createLocalViewStore();
