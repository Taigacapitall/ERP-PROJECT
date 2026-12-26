// Base SÉPARÉE du cache J1 (ADR-043) : effacer ou reconstruire le cache ne touche jamais la file.
import type { QueueStore } from "@vorpal/offline-core";

export const QUEUE_DB = "vorpal-queue";
const STORE = "queue";
const KEY = "state";
const OPEN_TIMEOUT_MS = 4000;

function open(factory: IDBFactory): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    let settled = false;
    const fail = () => {
      settled = true;
      clearTimeout(timer);
      reject(new Error("idb_unavailable"));
    };
    const timer = setTimeout(fail, OPEN_TIMEOUT_MS);
    const request = factory.open(QUEUE_DB, 1);
    request.onupgradeneeded = () => {
      // Jamais de suppression de magasin ici : la file n'est pas reconstructible.
      if (!request.result.objectStoreNames.contains(STORE)) request.result.createObjectStore(STORE);
    };
    request.onsuccess = () => {
      clearTimeout(timer);
      const db = request.result;
      if (settled) {
        db.close();
        return;
      }
      db.onversionchange = () => {
        db.close();
      };
      resolve(db);
    };
    request.onerror = fail;
  });
}

async function transact(factory: IDBFactory, mode: IDBTransactionMode, work: (store: IDBObjectStore, done: (value: unknown) => void) => void): Promise<unknown> {
  const db = await open(factory);
  try {
    return await new Promise((resolve, reject) => {
      const transaction = db.transaction(STORE, mode, { durability: "strict" });
      let result: unknown;
      transaction.oncomplete = () => {
        resolve(result);
      };
      transaction.onabort = () => {
        reject(new Error("idb_write_failed"));
      };
      work(transaction.objectStore(STORE), (value) => {
        result = value;
      });
    });
  } finally {
    db.close();
  }
}

export function createIdbQueueStore(factory: IDBFactory): QueueStore {
  return {
    read: () =>
      transact(factory, "readonly", (store, done) => {
        const request = store.get(KEY);
        request.onsuccess = () => {
          done(request.result as unknown);
        };
      }),
    async update(change) {
      await transact(factory, "readwrite", (store) => {
        const request = store.get(KEY);
        request.onsuccess = () => {
          try {
            const next = change(request.result as unknown);
            if (next !== undefined) store.put(next, KEY); // quota dépassé : la transaction est annulée
          } catch {
            store.transaction.abort();
          }
        };
      });
    },
  };
}
