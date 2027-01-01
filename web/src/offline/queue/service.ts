// Branche la file sur l'application : quand envoyer, au nom de qui, et l'avertissement à la déconnexion.
import type { QueryClient } from "@tanstack/react-query";
import { createWriteQueue, type AddResult, type NewOperation, type ReviveResult, type QueueOwner, type QueueStore, type QueueView } from "@vorpal/offline-core";

import type { ApiClient } from "@/api/client";
import { SESSION_KEY, type SessionState } from "@/features/auth/session/state";

import { createSender } from "./sender";

const CHANNEL = "vorpal-queue";
const LOCK = "vorpal-queue-flush";
const BLOCKED_DELAY_MS = 5 * 60 * 1000;

export interface QueueSnapshot extends QueueView {
  readonly sending: boolean;
  /** Dernier arrêt : session à rouvrir ou entreprise qui refuse les écritures. */
  readonly stopped: "auth" | "blocked" | null;
  /** Dernière opération enregistrée sur l'appareil (message de confirmation). */
  readonly saved: number;
  /** Déconnexion demandée avec des opérations en attente. */
  readonly leaving: number | null;
}

/** Web Locks : libéré d'office si l'onglet se ferme. Absent (HTTP simple) : bail du noyau. */
function webLock(): (<T>(task: () => Promise<T>) => Promise<T | undefined>) | undefined {
  if (typeof navigator === "undefined" || !("locks" in navigator)) return undefined;
  return <T>(task: () => Promise<T>) =>
    navigator.locks.request(LOCK, { ifAvailable: true }, (lock) => (lock === null ? Promise.resolve(undefined) : task())) as Promise<T | undefined>;
}

export function createQueueService(api: ApiClient, queryClient: QueryClient, store: QueueStore | null) {
  const exclusive = webLock();
  const queue = store === null ? null : createWriteQueue(store, exclusive === undefined ? {} : { exclusive });
  const listeners = new Set<() => void>();
  let snapshot: QueueSnapshot = { operations: [], history: [], readable: true, sending: false, stopped: null, saved: 0, leaving: null };
  let timer: ReturnType<typeof setTimeout> | undefined;
  let running: Promise<void> | null = null;
  let again = false;
  let answer: ((leave: boolean) => void) | null = null;
  const channel = queue === null || typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel(CHANNEL);

  function publish(next: Partial<QueueSnapshot>): void {
    snapshot = { ...snapshot, ...next };
    listeners.forEach((listener) => {
      listener();
    });
  }

  async function refresh(tell = false): Promise<void> {
    if (queue === null) return;
    publish(await queue.view());
    if (tell) channel?.postMessage("changed");
  }

  function session() {
    const state = queryClient.getQueryData<SessionState>(SESSION_KEY);
    return state?.status === "authenticated" ? state : null;
  }

  function owner(): QueueOwner | null {
    const current = session();
    return current?.me.entreprise ? { userId: current.me.utilisateur.id, companyId: current.me.entreprise.id } : null;
  }

  function schedule(at: number): void {
    clearTimeout(timer);
    timer = setTimeout(() => void flush(), Math.max(0, at - Date.now()));
  }

  async function send(): Promise<void> {
    const current = owner();
    // Session ouverte d'après l'instantané hors ligne : rien ne part avant un contrôle en ligne.
    if (queue === null || current === null || session()?.offline !== undefined) return;
    await refresh();
    const mine = (item: { readonly owner: QueueOwner; readonly status: string }) =>
      item.status === "pending" && item.owner.userId === current.userId && item.owner.companyId === current.companyId;
    if (!snapshot.operations.some(mine)) return;
    publish({ sending: true });
    try {
      // Le serveur confirme QUI enverra, sans toucher au jeton de l'application : il est lié à la session,
      // donc un jeton différent signale un autre compte ou une autre entreprise, et rien ne part.
      const { data } = await api.http.GET("/api/v1/auth/me");
      if (data === undefined || data.utilisateur.id !== current.userId || data.entreprise?.id !== current.companyId) {
        publish({ stopped: "auth" });
        return;
      }
      const token = data.csrf_token;
      const stillValid = () => {
        const now = owner();
        return api.csrf.get() === token && now?.userId === current.userId && now.companyId === current.companyId;
      };
      const sender = createSender(api, stillValid);
      const report = await queue.flush(current, async (operation) => {
        const result = await sender(operation);
        void refresh(true);
        return result;
      });
      publish({ stopped: report.stopped === "auth" || report.stopped === "blocked" ? report.stopped : null });
      // Verrou tenu par un autre onglet, ou pas encore rendu par un onglet fermé : on repasse.
      if (report.stopped === "busy") schedule(Date.now() + 3000);
      else if (report.nextAt !== null) schedule(report.nextAt);
      else if (report.stopped === "blocked") schedule(Date.now() + BLOCKED_DELAY_MS);
      if (report.sent > 0) void queryClient.invalidateQueries({ queryKey: ["ventes", current.companyId] });
    } catch {
      schedule(Date.now() + 15_000); // serveur injoignable au contrôle
    } finally {
      publish({ sending: false });
      await refresh(true);
    }
  }

  function flush(): Promise<void> {
    if (running !== null) {
      again = true;
      return running;
    }
    running = send().finally(() => {
      running = null;
      if (again) {
        again = false;
        void flush();
      }
    });
    return running;
  }

  async function now(): Promise<void> {
    await queue?.hurry();
    await flush();
  }

  if (queue !== null) {
    if (channel !== null) channel.onmessage = () => void refresh();
    if (typeof window !== "undefined") window.addEventListener("online", () => void now());
    let last = "";
    queryClient.getQueryCache().subscribe((event) => {
      if (event.type !== "updated" || event.action.type !== "success" || (event.query.queryKey as readonly unknown[])[0] !== SESSION_KEY[0]) return;
      const current = owner();
      const key = current === null || session()?.offline !== undefined ? "" : `${current.userId}/${current.companyId}`;
      const changed = key !== last;
      last = key;
      if (changed && key !== "") void now();
    });
    void refresh();
  }

  return {
    enabled: queue !== null,
    subscribe(listener: () => void): () => void {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    snapshot: (): QueueSnapshot => snapshot,
    owner,
    /** « added » seulement si l'écriture sur l'appareil est confirmée. */
    async add(operation: Omit<NewOperation, "owner">): Promise<AddResult> {
      const current = owner();
      if (queue === null || current === null) return "storage";
      const result = await queue.add({ ...operation, owner: current });
      if (result === "added") {
        await refresh(true);
        publish({ saved: snapshot.saved + 1 });
        void flush();
      }
      return result;
    },
    flush: now,
    /** Poste révoqué : à appeler tant que la session désigne encore l'entreprise. */
    async revoked(): Promise<void> {
      if (queue === null) return;
      await queue.block(owner()?.companyId ?? null, { status: 403, code: "device_revoked" });
      await refresh(true);
    },
    async retry(entityId: string): Promise<ReviveResult> {
      const result = (await queue?.retry(entityId)) ?? "storage";
      await refresh(true);
      await flush();
      return result;
    },
    async correct(entityId: string, body: Readonly<Record<string, unknown>>): Promise<ReviveResult | "forbidden"> {
      const result = (await queue?.correct(entityId, body, crypto.randomUUID())) ?? "storage";
      await refresh(true);
      await flush();
      return result;
    },
    async discard(entityId: string): Promise<void> {
      await queue?.discard(entityId);
      await refresh(true);
    },
    /** Q-6 : vrai si la déconnexion peut continuer. */
    async confirmLeave(): Promise<boolean> {
      const current = session();
      if (queue === null || current === null) return true;
      await refresh();
      const waiting = snapshot.operations.filter((item) => item.owner.userId === current.me.utilisateur.id).length;
      if (waiting === 0) return true;
      publish({ leaving: waiting });
      return new Promise<boolean>((resolve) => {
        answer = resolve;
      });
    },
    answerLeave(leave: boolean): void {
      publish({ leaving: null });
      answer?.(leave);
      answer = null;
    },
  };
}

export type QueueService = ReturnType<typeof createQueueService>;
