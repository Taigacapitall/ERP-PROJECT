import {
  createMemoryStore,
  createOfflineCache,
  offlineAccess,
  rightsFingerprint,
  synchronize,
  MAX_OFFLINE_MS,
  MAX_ROWS,
  type CachedRow,
  type ChangeEntry,
  type ChangePage,
  type ListName,
  type LocalStore,
  type SyncSource,
} from "@vorpal/offline-core";
import { describe, expect, it } from "vitest";

const OWNER = { userId: "u1", companyId: "c1" };
const INFO = { userName: "Alice", companySlug: "acme", companyName: "Acme", permissions: ["ventes.view"] };
const RIGHTS = rightsFingerprint("lecteur", ["ventes.view"]);

const row = (id: string, version = 1, sort = "2026-12-01"): CachedRow => ({ id, version, sort, data: { id, version } });
const ids = async (cache: ReturnType<typeof createOfflineCache>, list: ListName) =>
  (await cache.read())?.lists[list]?.rows.map((item) => item.id);

async function opened(store: LocalStore = createMemoryStore(), now: () => number = () => 1000) {
  const cache = createOfflineCache(store, { now });
  await cache.open({ ...OWNER, rights: RIGHTS }, INFO);
  return cache;
}

const entry = (entity_type: string, id: string, op = "upsert", version = 2): ChangeEntry => ({
  entity_type,
  id,
  op,
  version,
  updated_at: "2026-12-02T00:00:00Z",
  href: `/api/v1/${entity_type}s/${id}`,
});

function source(pages: (ChangePage | Error)[], over: Partial<SyncSource> = {}) {
  const read: string[] = [];
  const cursors: (string | null)[] = [];
  const value: SyncSource = {
    changes: (cursor) => {
      cursors.push(cursor);
      const next = pages.shift() ?? { items: [], next_cursor: cursor, has_more: false };
      return next instanceof Error ? Promise.reject(next) : Promise.resolve(next);
    },
    read: (item) => {
      read.push(item.id);
      return Promise.resolve(row(item.id, item.version));
    },
    isExpiredCursor: (error) => error instanceof Error && error.message === "cursor_expired",
    fetchList: (list) => Promise.resolve([row(`fresh-${list}`)]),
    summaries: (wanted) => Promise.resolve(Object.fromEntries(wanted.map((id) => [id, { id }]))),
    ...over,
  };
  return { value, read, cursors };
}

const page = (items: ChangeEntry[], cursor: string, more = false): ChangePage => ({ items, next_cursor: cursor, has_more: more });

describe("cache", () => {
  it("fusionne sans reculer de version, remplace une liste complète, plafonne aux plus récentes", async () => {
    const cache = await opened();
    await cache.record(OWNER, "invoices", [row("a", 3), row("b")], false);
    await cache.record(OWNER, "invoices", [row("a", 2), row("c")], false);
    expect((await cache.read())?.lists.invoices?.rows.find((item) => item.id === "a")?.version).toBe(3);
    expect(await ids(cache, "invoices")).toEqual(["a", "b", "c"]);
    await cache.record(OWNER, "invoices", [row("c")], true);
    expect(await ids(cache, "invoices")).toEqual(["c"]);
    const many = Array.from({ length: MAX_ROWS + 5 }, (_, n) => row(`r${String(n)}`, 1, String(n).padStart(5, "0")));
    await cache.record(OWNER, "payments", many, false);
    const kept = await ids(cache, "payments");
    expect(kept).toHaveLength(MAX_ROWS);
    expect(kept).not.toContain("r0");
  });

  it("cloisonne : autre utilisateur ou autre entreprise, l'écriture est refusée", async () => {
    const cache = await opened();
    expect(await cache.record({ userId: "u2", companyId: "c1" }, "customers", [row("x")], false)).toBe(false);
    expect(await cache.record({ userId: "u1", companyId: "c2" }, "customers", [row("x")], false)).toBe(false);
    expect((await cache.read())?.lists).toEqual({});
  });

  it.each([
    ["utilisateur", { userId: "u2", companyId: "c1", rights: RIGHTS }],
    ["entreprise", { userId: "u1", companyId: "c2", rights: RIGHTS }],
    ["droits", { ...OWNER, rights: rightsFingerprint("lecteur", []) }],
  ])("efface tout quand change : %s", async (_name, scope) => {
    const cache = await opened();
    await cache.record(OWNER, "customers", [row("x")], false);
    await cache.open(scope, INFO);
    expect((await cache.read())?.lists).toEqual({});
  });

  it("effacement, puis aucune écriture tardive ne recrée de données", async () => {
    const cache = await opened();
    await cache.wipe();
    expect(await cache.record(OWNER, "customers", [row("x")], false)).toBe(false);
    expect(await cache.read()).toBeNull();
  });

  it("l'instantané vaut 12 heures, et une horloge reculée le périme", async () => {
    const state = await (await opened()).read();
    expect(offlineAccess(state, 1000 + MAX_OFFLINE_MS)).toBe("valid");
    expect(offlineAccess(state, 1001 + MAX_OFFLINE_MS)).toBe("expired");
    expect(offlineAccess(state, 1000 - 6 * 60_000)).toBe("expired");
    expect(offlineAccess(null, 0)).toBe("none");
  });

  it("stockage corrompu ou d'un autre schéma : ignoré ; stockage en panne : aucune exception", async () => {
    for (const bad of ["texte", { schema: 99 }, { schema: 1, epoch: "e" }]) {
      expect(await createOfflineCache(createMemoryStore(bad)).read()).toBeNull();
    }
    const broken: LocalStore = {
      read: () => Promise.reject(new Error("x")),
      update: () => Promise.reject(new Error("quota")),
      destroy: () => Promise.reject(new Error("x")),
    };
    const cache = createOfflineCache(broken);
    expect(await cache.read()).toBeNull();
    expect(await cache.open({ ...OWNER, rights: RIGHTS }, INFO)).toBe(false);
    await expect(cache.wipe()).resolves.toBeUndefined();
  });
});

describe("synchronisation D7", () => {
  it("premier parcours : suppressions appliquées, seules les lignes en cache sont relues", async () => {
    const cache = await opened();
    await cache.record(OWNER, "invoices", [row("a"), row("b")], false);
    await cache.record(OWNER, "unpaid", [row("b")], false);
    const api = source([page([entry("invoice", "a"), entry("invoice", "b", "delete"), entry("invoice", "inconnue")], "k1")], {
      // J5 : une ligne ignorée déclenche une relecture de la liste, sans relecture unitaire.
      fetchList: () => Promise.resolve([row("a"), row("inconnue")]),
    });
    expect(await synchronize(cache, api.value, OWNER)).toBe("done");
    expect(api.read).toEqual(["a"]);
    expect(await ids(cache, "invoices")).toEqual(["a", "inconnue"]);
    expect((await cache.read())?.cursor).toBe("k1");
  });

  it("ensuite : une nouveauté est relue ; une version déjà connue ne l'est pas", async () => {
    const cache = await opened();
    await cache.record(OWNER, "customers", [row("a", 5)], false);
    const api = source([page([], "k1"), page([entry("customer", "a", "upsert", 5), entry("customer", "n")], "k2")]);
    await synchronize(cache, api.value, OWNER);
    await synchronize(cache, api.value, OWNER);
    expect(api.read).toEqual(["n"]);
    expect(api.cursors).toEqual([null, "k1"]);
  });

  it("relecture 404 : la ligne est retirée", async () => {
    const cache = await opened();
    await cache.record(OWNER, "payments", [row("a")], false);
    await synchronize(cache, source([page([entry("payment", "a")], "k1")], { read: () => Promise.resolve(null) }).value, OWNER);
    expect(await ids(cache, "payments")).toEqual([]);
  });

  it("relecture en panne : le curseur n'avance pas, rien n'est modifié", async () => {
    const cache = await opened();
    await cache.record(OWNER, "payments", [row("a")], false);
    const api = source([page([entry("payment", "a")], "k1")], { read: () => Promise.reject(new Error("network")) });
    expect(await synchronize(cache, api.value, OWNER)).toBe("failed");
    expect((await cache.read())?.cursor).toBeNull();
    expect((await cache.read())?.lists.payments?.rows[0]?.version).toBe(1);
  });

  it("écriture locale refusée (quota) : curseur inchangé", async () => {
    let full = false;
    const inner = createMemoryStore();
    const cache = await opened({ ...inner, update: (change) => (full ? Promise.reject(new Error("quota")) : inner.update(change)) });
    await cache.record(OWNER, "payments", [row("a")], false);
    full = true;
    expect(await synchronize(cache, source([page([entry("payment", "a")], "k1")]).value, OWNER)).toBe("stopped");
    expect((await cache.read())?.cursor).toBeNull();
  });

  it("410 : vide et recharge les listes consultées, puis reprend depuis le début", async () => {
    const cache = await opened();
    await cache.record(OWNER, "customers", [row("vieux")], false);
    const api = source([new Error("cursor_expired"), page([], "neuf")]);
    expect(await synchronize(cache, api.value, OWNER)).toBe("done");
    expect(api.cursors).toEqual([null, null]);
    expect(await ids(cache, "customers")).toEqual(["fresh-customers"]);
    expect((await cache.read())?.cursor).toBe("neuf");
  });

  it("410 puis panne : aucune ancienne ligne ne reste", async () => {
    const cache = await opened();
    await cache.record(OWNER, "customers", [row("vieux")], false);
    const api = source([new Error("cursor_expired")], { fetchList: () => Promise.reject(new Error("network")) });
    expect(await synchronize(cache, api.value, OWNER)).toBe("failed");
    expect(await ids(cache, "customers")).toEqual([]);
  });

  it("un changement de paiement relit les impayés et les soldes", async () => {
    const cache = await opened();
    await cache.record(OWNER, "invoices", [row("a")], false);
    await cache.record(OWNER, "unpaid", [row("a")], false);
    await synchronize(cache, source([page([entry("payment", "p")], "k1")]).value, OWNER);
    expect(await ids(cache, "unpaid")).toEqual(["fresh-unpaid"]);
    expect((await cache.read())?.refs.summaries).toEqual({ a: { id: "a" } });
    expect((await cache.read())?.derivedStale).toBe(false);
  });

  it("effacement pendant la relecture : la réponse tardive est jetée", async () => {
    const cache = await opened();
    await cache.record(OWNER, "payments", [row("a")], false);
    const api = source([page([entry("payment", "a")], "k1")], {
      read: async () => {
        await cache.wipe();
        return row("a", 2);
      },
    });
    expect(await synchronize(cache, api.value, OWNER)).toBe("stopped");
    expect(await cache.read()).toBeNull();
  });

  it("rien en cache : aucune requête", async () => {
    const api = source([]);
    expect(await synchronize(await opened(), api.value, OWNER)).toBe("skipped");
    expect(api.cursors).toEqual([]);
  });
});
