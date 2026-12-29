// Lie le cache hors ligne à l'application : il OBSERVE le cache de requêtes (aucun écran n'est modifié).
import type { QueryClient } from "@tanstack/react-query";
import {
  createOfflineCache,
  offlineAccess,
  rightsFingerprint,
  synchronize,
  checkIntegrity,
  LISTS,
  type CacheState,
  type ListName,
  type LocalStore,
  type Owner,
  type RefName,
} from "@vorpal/offline-core";

import type { ApiClient } from "@/api/client";
import { ApiProblem } from "@/api/problem";
import { SESSION_KEY, type Me, type SessionState } from "@/features/auth/session/state";

import { toCachedRow } from "./rows";

const CHANNEL = "vorpal-offline";
const SYNC_GAP_MS = 30_000;
const UNREACHABLE = new Set([0, 502, 503, 504]);
const REF_KEYS: Readonly<Record<string, RefName>> = {
  "invoice-summary": "summaries",
  "customer-name": "customerNames",
  "invoice-number": "invoiceNumbers",
};

/** Le serveur n'a pas pu répondre : ni session absente, ni refus. */
export function isUnreachable(error: unknown): boolean {
  return error instanceof ApiProblem && UNREACHABLE.has(error.status);
}

function ownerOf(queryClient: QueryClient): Owner | null {
  const session = queryClient.getQueryData<SessionState>(SESSION_KEY);
  if (session?.status !== "authenticated" || session.offline !== undefined || session.me.entreprise === null) return null;
  return { userId: session.me.utilisateur.id, companyId: session.me.entreprise.id };
}

/** Seules une entreprise active, lisible par l'utilisateur, et une session complète donnent droit à un cache. */
function mayCache(me: Me): boolean {
  const statut = me.abonnement?.statut;
  return (
    !me.must_change_password &&
    !me.must_enroll_2fa &&
    me.entreprise?.statut === "active" &&
    statut !== "suspendu" &&
    statut !== "resilie" &&
    me.permissions.includes("ventes.view")
  );
}

function offlineSession(state: CacheState): SessionState {
  const { snapshot, scope } = state;
  const company = { id: scope.companyId, slug: snapshot.companySlug, nom: snapshot.companyName, statut: "active" };
  return {
    status: "authenticated",
    offline: { verifiedAt: snapshot.verifiedAt },
    me: {
      csrf_token: "",
      entreprise: company,
      entreprises: [company],
      must_change_password: false,
      must_enroll_2fa: false,
      permissions: [...snapshot.permissions],
      role: null,
      utilisateur: { id: scope.userId, email: "", nom: snapshot.userName },
      abonnement: null,
    },
  };
}

interface Capture {
  readonly list: ListName;
  readonly rows: ReturnType<typeof toCachedRow>[];
  readonly complete: boolean;
}

function capture(resource: string, params: unknown, data: unknown): Capture | null {
  const list = LISTS.find((name) => name === resource);
  const pages = (data as { readonly pages?: readonly { readonly items: readonly unknown[]; readonly has_more: boolean }[] } | undefined)?.pages;
  if (list === undefined || pages === undefined || !Array.isArray(params)) return null;
  const names = (params as readonly (readonly string[])[]).map((pair) => pair[0] ?? "");
  // Impayés calculés à une autre date : ils ne valent pas pour aujourd'hui.
  if (names.includes("filter[as_of][eq]")) return null;
  const complete = !names.some((name) => name.startsWith("filter[")) && pages.at(-1)?.has_more === false;
  return { list, complete, rows: pages.flatMap((page) => page.items).map((item) => toCachedRow(list, item)) };
}

export interface OfflineOptions {
  readonly store: LocalStore | null;
  readonly now?: () => number;
}

export function createOfflineService(api: ApiClient, queryClient: QueryClient, options: OfflineOptions) {
  const now = options.now ?? Date.now;
  const cache = options.store === null ? null : createOfflineCache(options.store, { now });
  const listeners = new Set<() => void>();
  let revision = 0;
  let expired = false;
  let lastSync = -Infinity;
  let syncing: Promise<void> | null = null;
  let checkDue = false;
  const channel = cache === null || typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel(CHANNEL);
  const pending = new Set<Promise<unknown>>();

  function changed(): void {
    revision += 1;
    listeners.forEach((listener) => {
      listener();
    });
  }

  function track(task: Promise<unknown>): void {
    const done = task.then(changed, () => undefined).finally(() => pending.delete(done));
    pending.add(done);
  }

  function wipe(): void {
    if (cache === null) return;
    track(cache.wipe());
    channel?.postMessage("wiped");
  }

  function sync(force = false): Promise<void> {
    const owner = ownerOf(queryClient);
    if (cache === null || owner === null) return Promise.resolve();
    if (syncing !== null) return syncing;
    if (!force && now() - lastSync < SYNC_GAP_MS) return Promise.resolve();
    lastSync = now();
    // Chargé à la demande : ne pèse pas sur le démarrage.
    syncing = import("./source")
      .then(async ({ createSyncSource }) => {
        const source = createSyncSource(api);
        if (!checkDue) {
          await synchronize(cache, source, owner);
          return;
        }
        // Après une coupure : contrôle d'intégrité (ADR-058), à refaire tant qu'il échoue.
        const { status } = await checkIntegrity(cache, source, owner);
        checkDue = status === "failed";
      })
      .catch(() => undefined)
      .then(() => {
      syncing = null;
      changed();
    });
    return syncing;
  }

  function onSession(session: SessionState): void {
    if (cache === null) return;
    if (session.status === "anonymous") {
      wipe();
      return;
    }
    if (session.offline !== undefined) return; // pas un contrôle en ligne
    const { me } = session;
    if (!mayCache(me) || me.entreprise === null) {
      wipe();
      return;
    }
    expired = false;
    const scope = {
      userId: me.utilisateur.id,
      companyId: me.entreprise.id,
      rights: rightsFingerprint(me.role, me.permissions),
    };
    track(
      cache.open(scope, {
        userName: me.utilisateur.nom,
        companySlug: me.entreprise.slug,
        companyName: me.entreprise.nom,
        permissions: me.permissions,
      }),
    );
    void sync();
  }

  if (cache !== null) {
    if (typeof window !== "undefined") {
      window.addEventListener("online", () => {
        checkDue = true;
        void sync(true);
      });
    }
    if (channel !== null) {
      channel.onmessage = () => {
        // Un autre onglet a effacé : ce qui n'est affiché que depuis le cache disparaît aussi.
        const session = queryClient.getQueryData<SessionState>(SESSION_KEY);
        if (session?.status === "authenticated" && session.offline !== undefined) {
          const signedOut: SessionState = { status: "anonymous", reason: "none" };
          queryClient.setQueryData<SessionState>(SESSION_KEY, signedOut);
        }
        changed();
      };
    }
    queryClient.getQueryCache().subscribe((event) => {
      if (event.type !== "updated" || event.action.type !== "success") return;
      const [root, entreprise, resource, detail] = event.query.queryKey as readonly unknown[];
      const data: unknown = event.query.state.data;
      if (root === SESSION_KEY[0]) {
        onSession(data as SessionState);
        return;
      }
      const owner = ownerOf(queryClient);
      if (owner === null) return;
      if (root === "navigation") {
        track(cache.setNavigation(owner, data));
        return;
      }
      // Réponse tardive d'une autre entreprise : ignorée.
      if (root !== "ventes" || entreprise !== owner.companyId || typeof resource !== "string") return;
      const found = capture(resource, detail, data);
      if (found !== null) {
        track(cache.record(owner, found.list, found.rows, found.complete));
        return;
      }
      const ref = REF_KEYS[resource];
      const [id, value] = Array.isArray(data) ? (data as readonly unknown[]) : [];
      if (ref !== undefined && typeof id === "string" && value !== null) {
        track(cache.recordRefs(owner, ref, { [id]: value }));
      }
    });
  }

  return {
    enabled: cache !== null,
    subscribe(listener: () => void): () => void {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    revision: (): number => revision,
    read: (): Promise<CacheState | null> => (cache === null ? Promise.resolve(null) : cache.read()),
    /** Vrai quand le dernier démarrage a trouvé un instantané de plus de 12 heures. */
    hasExpired: (): boolean => expired,
    wipe,
    sync,
    /** Attend les écritures en cours (tests). */
    async settled(): Promise<void> {
      while (pending.size > 0 || syncing !== null) await Promise.all([...pending, syncing]);
    },
    /** Démarrage : la session du serveur, ou à défaut l'instantané encore valable (H-5). */
    async startSession(fetchOnline: () => Promise<SessionState>): Promise<SessionState> {
      try {
        return await fetchOnline();
      } catch (error) {
        if (cache === null || !isUnreachable(error)) throw error;
        const state = await cache.read();
        const access = offlineAccess(state, now());
        if (access === "expired") {
          expired = true;
          wipe();
        }
        if (access !== "valid" || state === null) throw error;
        return offlineSession(state);
      }
    },
  };
}

export type OfflineService = ReturnType<typeof createOfflineService>;
