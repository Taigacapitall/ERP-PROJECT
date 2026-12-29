// Modèle du cache hors ligne (J1, ADR-039). TypeScript pur : ni DOM ni service worker (R8).

export const SCHEMA = 1;
/** Plafond de lignes gardées par liste (H-8). */
export const MAX_ROWS = 500;
/** Durée absolue après le dernier contrôle en ligne (H-5). */
export const MAX_OFFLINE_MS = 12 * 60 * 60 * 1000;
/** Recul d'horloge toléré avant de refuser l'instantané. */
export const CLOCK_SKEW_MS = 5 * 60 * 1000;

export const LISTS = ["customers", "invoices", "payments", "unpaid"] as const;
export type ListName = (typeof LISTS)[number];

/** Ordre qui décide quelles lignes survivent au plafond : les plus récentes ; impayés, les plus anciennes échéances. */
export const LIST_ORDER: Readonly<Record<ListName, "asc" | "desc">> = {
  customers: "desc",
  invoices: "desc",
  payments: "desc",
  unpaid: "asc",
};

export interface CachedRow {
  readonly id: string;
  readonly version: number;
  /** Clé de tri pour le plafond (date ISO). */
  readonly sort: string;
  /** La ligne telle que le serveur l'a envoyée : jamais recalculée (R4). */
  readonly data: unknown;
}

export interface ListState {
  readonly rows: readonly CachedRow[];
  /** Millisecondes : dernière lecture ou synchronisation réussie. */
  readonly updatedAt: number;
}

/** Qui possède le cache sur cet appareil (H-3). */
export interface Owner {
  readonly userId: string;
  readonly companyId: string;
}

export interface Scope extends Owner {
  /** Empreinte du rôle et des permissions : un changement vide le cache (H-4). */
  readonly rights: string;
}

/** Instantané MINIMAL de la session : jamais de jeton, de mot de passe, de cookie ni d'adresse. */
export interface SessionInfo {
  readonly userName: string;
  readonly companySlug: string;
  readonly companyName: string;
  readonly permissions: readonly string[];
}

export interface Snapshot extends SessionInfo {
  readonly verifiedAt: number;
  readonly navigation: unknown;
}

export const REFS = ["summaries", "customerNames", "invoiceNumbers"] as const;
export type RefName = (typeof REFS)[number];

export interface CacheState {
  readonly schema: typeof SCHEMA;
  /** Change à chaque ouverture ou remise à zéro : une écriture tardive porte l'ancienne valeur et est refusée. */
  readonly epoch: string;
  readonly scope: Scope;
  readonly snapshot: Snapshot;
  readonly lists: Partial<Record<ListName, ListState>>;
  readonly refs: Readonly<Record<RefName, Readonly<Record<string, unknown>>>>;
  readonly cursor: string | null;
  /** Vrai quand le flux a été parcouru une fois jusqu'au bout. */
  readonly caughtUp: boolean;
  /** Vrai tant que les données dérivées (impayés, soldes) doivent être relues. */
  readonly derivedStale: boolean;
  /** J5 : des lignes ont été ignorées ; les listes chargées sont à relire une fois le flux rattrapé. */
  readonly refill?: boolean;
}

export function rightsFingerprint(role: string | null, permissions: readonly string[]): string {
  return JSON.stringify([role, [...permissions].sort()]);
}

export function offlineAccess(state: CacheState | null, now: number): "valid" | "expired" | "none" {
  if (state === null) return "none";
  const age = now - state.snapshot.verifiedAt;
  return age > MAX_OFFLINE_MS || age < -CLOCK_SKEW_MS ? "expired" : "valid";
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isRow(value: unknown): boolean {
  return isRecord(value) && typeof value.id === "string" && typeof value.version === "number" && typeof value.sort === "string" && isRecord(value.data);
}

/** Tout ce qui vient du stockage est suspect : forme inattendue ou autre version de schéma = rien. */
export function parseState(value: unknown): CacheState | null {
  if (!isRecord(value) || value.schema !== SCHEMA || typeof value.epoch !== "string") return null;
  const { scope, snapshot, lists, refs, cursor } = value;
  if (!isRecord(scope) || !isRecord(snapshot) || !isRecord(lists) || !isRecord(refs)) return null;
  if (![scope.userId, scope.companyId, scope.rights].every((part) => typeof part === "string")) return null;
  if (![snapshot.userName, snapshot.companySlug, snapshot.companyName].every((part) => typeof part === "string")) return null;
  if (typeof snapshot.verifiedAt !== "number" || !Array.isArray(snapshot.permissions)) return null;
  if (cursor !== null && typeof cursor !== "string") return null;
  if (!REFS.every((name) => isRecord(refs[name]))) return null;
  const listsOk = Object.values(lists).every(
    (list) => isRecord(list) && typeof list.updatedAt === "number" && Array.isArray(list.rows) && list.rows.every(isRow),
  );
  return listsOk ? (value as unknown as CacheState) : null;
}
