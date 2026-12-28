// Pont vers la coque Tauri (J4) : mêmes interfaces que le web (`fetch`, `LocalStore`, `QueueStore`), sans dépendance.
import type { LocalStore, QueueStore } from "@vorpal/offline-core";

export type Invoke = (command: string, args?: Record<string, unknown>) => Promise<unknown>;

export interface DesktopStatus {
  readonly code: "ok" | "config" | "keyring" | "database";
  readonly detail: string;
}

interface Document {
  readonly value: string | null;
  readonly rev: number;
}

interface NativeResponse {
  readonly status: number;
  readonly headers: [string, string][];
  readonly body: number[];
}

type Name = "cache" | "queue";

/** Statuts qui interdisent un corps dans `Response`. */
const EMPTY = new Set([204, 205, 304]);
const ATTEMPTS = 8;

function parse(value: string | null): unknown {
  if (value === null) return null;
  try {
    return JSON.parse(value) as unknown;
  } catch {
    return null;
  }
}

function document_(invoke: Invoke, name: Name) {
  // Les écritures d'une même fenêtre passent une à une ; la révision protège contre un autre processus.
  let tail: Promise<unknown> = Promise.resolve();
  const read = async () => parse(((await invoke("store_read", { name })) as Document).value);
  /** `change` rend `undefined` : rien à écrire ; `null` : effacer. */
  function update(change: (current: unknown) => unknown): Promise<void> {
    const run = async () => {
      for (let attempt = 0; attempt < ATTEMPTS; attempt += 1) {
        const { value, rev } = (await invoke("store_read", { name })) as Document;
        const next = change(parse(value));
        if (next === undefined) return;
        const written = await invoke("store_write", { name, rev, value: next === null ? null : JSON.stringify(next) });
        if (written === true) return;
      }
      throw new Error("desktop_write_failed");
    };
    const result = tail.then(run);
    tail = result.catch(() => undefined);
    return result;
  }
  return { read, update };
}

export function createDesktopCache(invoke: Invoke): LocalStore {
  const { read, update } = document_(invoke, "cache");
  return {
    read,
    update,
    destroy: async () => {
      await invoke("store_write", { name: "cache", value: null, rev: null });
    },
  };
}

export function createDesktopQueue(invoke: Invoke): QueueStore {
  return document_(invoke, "queue");
}

/** `fetch` relayé par Rust : une panne réseau rejette, comme dans un navigateur. */
export function createDesktopFetch(invoke: Invoke): (request: Request) => Promise<Response> {
  return async (request) => {
    const aborted = () => new DOMException("aborted", "AbortError");
    if (request.signal.aborted) throw aborted();
    const url = new URL(request.url);
    const body = request.body === null ? null : Array.from(new Uint8Array(await request.arrayBuffer()));
    const call = invoke("api_request", {
      request: { method: request.method, path: url.pathname + url.search, headers: [...request.headers], body },
    }).catch(() => {
      throw new TypeError("desktop_network_error");
    }) as Promise<NativeResponse>;
    const reply = await new Promise<NativeResponse>((resolve, reject) => {
      const stop = () => {
        reject(aborted());
      };
      request.signal.addEventListener("abort", stop, { once: true });
      void call.then(resolve, reject).finally(() => {
        request.signal.removeEventListener("abort", stop);
      });
    });
    return new Response(EMPTY.has(reply.status) ? null : new Uint8Array(reply.body), { status: reply.status, headers: reply.headers });
  };
}
