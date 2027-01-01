// File d'écriture hors ligne (J2, ADR-043). TypeScript pur : ni DOM ni service worker (R8).

export const QUEUE_SCHEMA = 1;
/** Liste FERMÉE (Q-1) : émission, annulation, avoir, suppression et export n'existent pas ici. */
export const OPERATION_KINDS = ["customer.create", "payment.create", "invoice.draft"] as const;
export type OperationKind = (typeof OPERATION_KINDS)[number];

export interface QueueOwner {
  readonly userId: string;
  readonly companyId: string;
}

export interface OperationProblem {
  readonly status: number;
  readonly code: string;
}

export interface Operation {
  readonly kind: OperationKind;
  /** UUID choisi par le client : identifie l'entité ET l'opération. */
  readonly entityId: string;
  readonly idempotencyKey: string;
  readonly owner: QueueOwner;
  readonly createdAt: number;
  /** Corps de la requête ; montants en chaînes, jamais de jeton ni de cookie. */
  readonly body: Readonly<Record<string, unknown>>;
  readonly label: string;
  /** Vrai dès qu'un envoi a pu atteindre le serveur : lire par identifiant avant de renvoyer. */
  readonly sent: boolean;
  readonly status: "pending" | "review";
  readonly attempts: number;
  readonly nextAttemptAt: number;
  readonly problem: OperationProblem | null;
  /** J3b : la saisie a été corrigée ; la présence de l'élément sur le serveur ne prouve plus rien. */
  readonly corrected?: boolean;
}

export type NewOperation = Pick<Operation, "kind" | "entityId" | "idempotencyKey" | "owner" | "body" | "label" | "sent">;

export type SendResult =
  | { readonly type: "done" }
  /** Panne passagère : réseau, 5xx, 429. */
  | { readonly type: "retry"; readonly problem: OperationProblem; readonly retryAfterMs?: number }
  /** Rien à reprocher à l'opération : session, entreprise en lecture seule ou suspendue. */
  | { readonly type: "pause"; readonly reason: "auth" | "blocked" }
  /** Refus métier : « à revoir », jamais effacée. */
  | { readonly type: "refused"; readonly problem: OperationProblem };

export interface FlushReport {
  readonly sent: number;
  readonly stopped: "auth" | "blocked" | "wait" | "busy" | "storage" | "format" | null;
  /** Instant du prochain essai utile, si la file attend. */
  readonly nextAt: number | null;
}

/** Un document lu et réécrit d'un seul bloc. `update` est ATOMIQUE et rejette si rien n'a été écrit. */
export interface QueueStore {
  read(): Promise<unknown>;
  update(change: (current: unknown) => unknown): Promise<void>;
}

export interface HistoryEntry {
  readonly entityId: string;
  readonly kind: OperationKind;
  readonly label: string;
  readonly owner: QueueOwner;
  readonly at: number;
  readonly event: "queued" | "sending" | "sent" | "refused" | "retried" | "corrected" | "discarded";
  readonly body?: Operation["body"];
  readonly code?: string;
}

/** C-7 : seules les réussites sont purgées, 30 jours après. */
export const SENT_KEEP_MS = 30 * 24 * 60 * 60 * 1000;

export interface QueueView {
  /** Journal J3, écrit dans le même bloc que le changement qu'il décrit. */
  readonly history: readonly HistoryEntry[];
  readonly operations: readonly Operation[];
  /** Faux : document écrit par une version plus récente, laissé intact. */
  readonly readable: boolean;
}

interface Lease {
  readonly holder: string;
  readonly until: number;
}

interface QueueState {
  readonly schema: typeof QUEUE_SCHEMA;
  readonly operations: readonly Operation[];
  readonly lease: Lease | null;
  readonly history?: readonly HistoryEntry[];
}

export type AddResult = "added" | "storage" | "format" | "forbidden";
/** « stale » : l'opération n'est plus « à revoir » (autre onglet) ; rien n'a été écrit. */
export type ReviveResult = "ok" | "stale" | "storage" | "format";

const EMPTY: QueueState = { schema: QUEUE_SCHEMA, operations: [], lease: null };
const LEASE_MS = 45_000;
const MAX_DELAY_MS = 5 * 60 * 1000;
/** Aucun numéro légal ni provisoire, aucun état de document (Q-7). */
const FORBIDDEN_KEYS = ["number", "status", "certification", "invoice_number"];

export function retryDelay(attempts: number): number {
  return Math.min(MAX_DELAY_MS, 2000 * 2 ** Math.min(attempts - 1, 10));
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isOperation(value: unknown): value is Operation {
  return (
    isRecord(value) &&
    OPERATION_KINDS.includes(value.kind as OperationKind) &&
    typeof value.entityId === "string" &&
    typeof value.idempotencyKey === "string" &&
    isRecord(value.owner) &&
    typeof value.owner.userId === "string" &&
    typeof value.owner.companyId === "string" &&
    isRecord(value.body) &&
    (value.status === "pending" || value.status === "review")
  );
}

function log(state: QueueState, item: Operation, at: number, event: HistoryEntry["event"], code?: string): QueueState {
  const { entityId, kind, label, owner } = item;
  const entry: HistoryEntry = { entityId, kind, label, owner, at, event, body: item.body, ...(code === undefined ? {} : { code }) };
  const all = [...(state.history ?? []), entry];
  const done = new Set(all.filter((e) => e.event === "sent" && at - e.at > SENT_KEEP_MS).map((e) => e.entityId));
  return { ...state, history: all.filter((e) => !done.has(e.entityId)) };
}

/** `null` : format inconnu. Contrairement au cache J1, on n'efface JAMAIS ce qu'on ne sait pas lire. */
function parse(value: unknown): QueueState | null {
  if (value === null || value === undefined) return EMPTY;
  if (!isRecord(value) || value.schema !== QUEUE_SCHEMA || !Array.isArray(value.operations)) return null;
  return value.operations.every(isOperation) ? (value as unknown as QueueState) : null;
}

function sameOwner(a: QueueOwner, b: QueueOwner): boolean {
  return a.userId === b.userId && a.companyId === b.companyId;
}

/** L'opération « créer le client » dont celle-ci dépend, si elle est encore dans la file. */
export function dependencyOf(operation: Operation, all: readonly Operation[]): Operation | undefined {
  if (operation.kind === "customer.create") return undefined;
  return all.find(
    (other) => other.kind === "customer.create" && other.entityId === operation.body.customer_id && sameOwner(other.owner, operation.owner),
  );
}

export interface QueueOptions {
  readonly now?: () => number;
  /** Verrou entre onglets ; absent : bail enregistré dans la file. `undefined` rendu : déjà pris. */
  readonly exclusive?: <T>(task: () => Promise<T>) => Promise<T | undefined>;
  readonly holder?: string;
}

export function createWriteQueue(store: QueueStore, options: QueueOptions = {}) {
  const now = options.now ?? Date.now;
  const holder = options.holder ?? `${String(now())}-${Math.random().toString(36).slice(2)}`;
  let flushing = false;

  async function view(): Promise<QueueView> {
    try {
      const state = parse(await store.read());
      return state === null ? { operations: [], history: [], readable: false } : { operations: state.operations, history: state.history ?? [], readable: true };
    } catch {
      return { operations: [], history: [], readable: false };
    }
  }

  /** `change` rend le nouvel état ; format inconnu : le document est réécrit à l'identique. */
  async function mutate(change: (state: QueueState) => QueueState): Promise<"ok" | "storage" | "format"> {
    const seen = { readable: true };
    try {
      await store.update((current) => {
        const state = parse(current);
        seen.readable = state !== null;
        return state === null ? current : change(state);
      });
    } catch {
      return "storage";
    }
    return seen.readable ? "ok" : "format";
  }

  const patch = (entityId: string, change: (operation: Operation) => Operation | null, event?: HistoryEntry["event"], code?: string) =>
    mutate((state) => {
      const found = state.operations.find((item) => item.entityId === entityId);
      if (found === undefined) return state;
      const operations = state.operations.flatMap((item) => {
        if (item !== found) return [item];
        const next = change(item);
        return next === null ? [] : [next];
      });
      const next = { ...state, operations };
      return event === undefined ? next : log(next, found, now(), event, code);
    });

  /** Remet en attente une opération « à revoir », et seulement elle. */
  async function revive(entityId: string, change: (operation: Operation) => Operation, event: HistoryEntry["event"]): Promise<ReviveResult> {
    const seen = { applied: false };
    const written = await mutate((state) => {
      const found = state.operations.find((item) => item.entityId === entityId && item.status === "review");
      seen.applied = found !== undefined;
      if (found === undefined) return state;
      const next = change(found);
      return log({ ...state, operations: state.operations.map((item) => (item === found ? next : item)) }, next, now(), event);
    });
    if (written !== "ok") return written;
    return seen.applied ? "ok" : "stale";
  }

  async function add(input: NewOperation): Promise<AddResult> {
    if (!OPERATION_KINDS.includes(input.kind) || FORBIDDEN_KEYS.some((key) => key in input.body)) return "forbidden";
    const operation: Operation = { ...input, createdAt: now(), status: "pending", attempts: 0, nextAttemptAt: 0, problem: null };
    const written = await mutate((state) =>
      state.operations.some((other) => other.entityId === input.entityId)
        ? state
        : log({ ...state, operations: [...state.operations, operation] }, operation, now(), "queued"),
    );
    return written === "ok" ? "added" : written;
  }

  /** Prend ou renouvelle le bail ; faux si un autre onglet le détient encore. */
  async function lease(): Promise<"ok" | "busy" | "storage" | "format"> {
    const seen = { taken: false };
    const written = await mutate((state) => {
      seen.taken = state.lease === null || state.lease.holder === holder || state.lease.until <= now();
      return seen.taken ? { ...state, lease: { holder, until: now() + LEASE_MS } } : state;
    });
    if (written !== "ok") return written;
    return seen.taken ? "ok" : "busy";
  }

  const release = () => mutate((state) => (state.lease?.holder === holder ? { ...state, lease: null } : state));

  async function run(owner: QueueOwner, send: (operation: Operation) => Promise<SendResult>): Promise<FlushReport> {
    let sent = 0;
    const stop = (stopped: FlushReport["stopped"], nextAt: number | null = null): FlushReport => ({ sent, stopped, nextAt });
    const tried = new Set<string>();
    for (;;) {
      if (options.exclusive === undefined) {
        const held = await lease();
        if (held !== "ok") return stop(held, held === "busy" ? now() + LEASE_MS : null);
      }
      const current = await view();
      if (!current.readable) return stop("format");
      const operation = current.operations.find(
        (item) =>
          sameOwner(item.owner, owner) &&
          item.status === "pending" &&
          !tried.has(item.entityId) &&
          dependencyOf(item, current.operations) === undefined,
      );
      if (operation === undefined) return stop(null);
      if (operation.nextAttemptAt > now()) return stop("wait", operation.nextAttemptAt);
      tried.add(operation.entityId);
      // Écrit AVANT l'envoi : un onglet fermé pendant la requête relira l'entité avant de renvoyer.
      if ((await patch(operation.entityId, (item) => ({ ...item, sent: true }), "sending")) !== "ok") return stop("storage");
      let result: SendResult;
      try {
        result = await send(operation);
      } catch {
        result = { type: "retry", problem: { status: 0, code: "network_error" } };
      }
      if (result.type === "pause") return stop(result.reason);
      if (result.type === "done") {
        sent += 1;
        // Journalisé même si un autre onglet l'a abandonnée pendant l'envoi : le serveur l'a reçue.
        const written = await mutate((state) =>
          log({ ...state, operations: state.operations.filter((item) => item.entityId !== operation.entityId) }, operation, now(), "sent"),
        );
        if (written !== "ok") return stop("storage");
      } else if (result.type === "refused") {
        const { problem } = result;
        await patch(operation.entityId, (item) => ({ ...item, status: "review", problem }), "refused", problem.code);
      } else {
        const attempts = operation.attempts + 1;
        const nextAttemptAt = now() + (result.retryAfterMs ?? retryDelay(attempts));
        const { problem } = result;
        await patch(operation.entityId, (item) => ({ ...item, attempts, nextAttemptAt, problem }));
        // L'ordre est conservé : rien ne passe devant une opération en attente d'un nouvel essai.
        return stop("wait", nextAttemptAt);
      }
    }
  }

  return {
    view,
    add,
    /** Rejoue en ordre, un envoi à la fois, les seules opérations de `owner`. */
    async flush(owner: QueueOwner, send: (operation: Operation) => Promise<SendResult>): Promise<FlushReport> {
      const busy: FlushReport = { sent: 0, stopped: "busy", nextAt: null };
      if (flushing) return busy;
      flushing = true;
      try {
        if (options.exclusive !== undefined) return (await options.exclusive(() => run(owner, send))) ?? busy;
        try {
          return await run(owner, send);
        } finally {
          await release();
        }
      } finally {
        flushing = false;
      }
    },
    /** Poste révoqué : tout ce qui attend passe « à revoir », rien n'est effacé. `null` : entreprise inconnue. */
    block: (companyId: string | null, problem: OperationProblem) =>
      mutate((state) => {
        const hit = (item: Operation) => item.status === "pending" && (companyId === null || item.owner.companyId === companyId);
        return state.operations.filter(hit).reduce<QueueState>((next, item) => log(next, item, now(), "refused", problem.code), {
          ...state,
          operations: state.operations.map((item) => (hit(item) ? { ...item, status: "review" as const, problem } : item)),
        });
      }),
    /** Retour du réseau ou demande explicite : les attentes tombent, sauf un délai imposé par 429. */
    hurry: () =>
      mutate((state) => ({
        ...state,
        operations: state.operations.map((item) => (item.problem?.status === 429 ? item : { ...item, nextAttemptAt: 0 })),
      })),
    retry: (entityId: string) =>
      revive(entityId, (item) => ({ ...item, status: "pending", attempts: 0, nextAttemptAt: 0, problem: null }), "retried"),
    /** C-4 : saisie corrigée d'une opération « à revoir », avec une nouvelle clé. */
    correct: (entityId: string, body: Operation["body"], idempotencyKey: string): Promise<ReviveResult | "forbidden"> =>
      FORBIDDEN_KEYS.some((key) => key in body)
        ? Promise.resolve("forbidden")
        : revive(
            entityId,
            (item) => ({ ...item, body, idempotencyKey, corrected: true, status: "pending", attempts: 0, nextAttemptAt: 0, problem: null }),
            "corrected",
          ),
    /** Suppression demandée par la personne ; les opérations qui en dépendaient passent « à revoir ». */
    discard: (entityId: string) =>
      mutate((state) => {
        const removed = state.operations.find((item) => item.entityId === entityId);
        if (removed === undefined) return state;
        const orphan = (item: Operation) => dependencyOf(item, [removed]) !== undefined;
        const operations = state.operations
          .filter((item) => item !== removed)
          .map((item) => (orphan(item) ? { ...item, status: "review" as const, problem: { status: 0, code: "dependency_removed" } } : item));
        return state.operations
          .filter(orphan)
          .reduce((next, item) => log(next, item, now(), "refused", "dependency_removed"), log({ ...state, operations }, removed, now(), "discarded"));
      }),
  };
}

export type WriteQueue = ReturnType<typeof createWriteQueue>;
