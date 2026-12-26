// Mise en œuvre IndexedDB de `LocalStore` (ADR-039) : IndexedDB natif, un magasin, un document.
import type { LocalStore } from "@vorpal/offline-core";

export const DB_NAME = "vorpal-offline";
const DB_VERSION = 1;
const STORE = "cache";
const KEY = "state";
/** Une base bloquée ne doit jamais retenir le démarrage. */
const OPEN_TIMEOUT_MS = 2000;

function failure(): Error {
  return new Error("idb_unavailable");
}

function open(factory: IDBFactory): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    let settled = false;
    const timer = setTimeout(() => {
      settled = true;
      reject(failure());
    }, OPEN_TIMEOUT_MS);
    const request = factory.open(DB_NAME, DB_VERSION);
    request.onupgradeneeded = () => {
      // Migration : un cache se reconstruit, il ne se convertit pas.
      const db = request.result;
      for (const name of Array.from(db.objectStoreNames)) db.deleteObjectStore(name);
      db.createObjectStore(STORE);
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
    request.onerror = () => {
      clearTimeout(timer);
      reject(failure());
    };
  });
}

async function run<T>(factory: IDBFactory, mode: IDBTransactionMode, work: (store: IDBObjectStore, done: (value: T) => void) => void): Promise<T> {
  const db = await open(factory);
  try {
    return await new Promise<T>((resolve, reject) => {
      const transaction = db.transaction(STORE, mode);
      let result: T;
      transaction.oncomplete = () => {
        resolve(result);
      };
      transaction.onabort = () => {
        reject(failure());
      };
      work(transaction.objectStore(STORE), (value) => {
        result = value;
      });
    });
  } finally {
    db.close();
  }
}

export function createIdbStore(factory: IDBFactory): LocalStore {
  return {
    read: () =>
      run<unknown>(factory, "readonly", (store, done) => {
        const request = store.get(KEY);
        request.onsuccess = () => {
          done(request.result as unknown);
        };
      }),
    // Lecture et écriture dans UNE transaction : atomique entre onglets.
    update: (change) =>
      run<undefined>(factory, "readwrite", (store) => {
        const request = store.get(KEY);
        request.onsuccess = () => {
          try {
            const next = change(request.result as unknown);
            if (next === null) store.delete(KEY);
            else store.put(next, KEY);
          } catch {
            store.transaction.abort();
          }
        };
      }),
    destroy: () =>
      new Promise<void>((resolve) => {
        const request = factory.deleteDatabase(DB_NAME);
        request.onsuccess = request.onerror = request.onblocked = () => {
          resolve();
        };
      }),
  };
}
