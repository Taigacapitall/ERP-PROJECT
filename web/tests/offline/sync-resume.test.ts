// J5 : reprise de la synchronisation. Ces cas perdaient des lignes avant J5.
import { createMemoryStore, createOfflineCache, rightsFingerprint, synchronize, type CachedRow, type ChangeEntry, type SyncSource } from "@vorpal/offline-core";
import { describe, expect, it } from "vitest";

const OWNER = { userId: "u1", companyId: "c1" };
const INFO = { userName: "A", companySlug: "a", companyName: "A", permissions: ["ventes.view"] };
const row = (id: string): CachedRow => ({ id, version: 1, sort: "2026-12-01", data: { id } });
const entry = (id: string): ChangeEntry => ({ entity_type: "customer", id, op: "upsert", version: 1, updated_at: "2026-12-01T00:00:00Z", href: `/api/v1/customers/${id}` });

async function setup(server: string[], faults: Error[] = []) {
  const cache = createOfflineCache(createMemoryStore(), { now: () => 1000 });
  await cache.open({ ...OWNER, rights: rightsFingerprint("r", INFO.permissions) }, INFO);
  await cache.record(OWNER, "customers", server.map(row), true);
  const state = { expire: false };
  const source: SyncSource = {
    changes: (cursor) => {
      if (state.expire && cursor !== null) return Promise.reject(new Error("cursor_expired"));
      return Promise.resolve({ items: server.map(entry), next_cursor: "n", has_more: false });
    },
    read: (item) => Promise.resolve(row(item.id)),
    isExpiredCursor: (error) => error instanceof Error && error.message === "cursor_expired",
    fetchList: () => {
      const fault = faults.shift();
      return fault === undefined ? Promise.resolve(server.map(row)) : Promise.reject(fault);
    },
    summaries: () => Promise.resolve({}),
  };
  const ids = async () => (await cache.read())?.lists.customers?.rows.map((item) => item.id).sort();
  return { cache, source, state, ids };
}

describe("J5 : reprise", () => {
  it("un élément créé avant la fin du premier parcours n'est pas perdu", async () => {
    const server = ["a"];
    const { cache, source, ids } = await setup(server);
    server.push("b");
    expect(await synchronize(cache, source, OWNER)).toBe("done");
    expect(await ids()).toEqual(["a", "b"]);
  });

  it("une coupure pendant la resynchronisation complète ne laisse pas la liste vide", async () => {
    const server = ["a", "b"];
    const faults: Error[] = [];
    const { cache, source, state, ids } = await setup(server, faults);
    await synchronize(cache, source, OWNER);
    state.expire = true;
    faults.push(new Error("coupure"));
    expect(await synchronize(cache, source, OWNER)).toBe("failed");
    state.expire = false;
    expect(await synchronize(cache, source, OWNER)).toBe("done");
    expect(await ids()).toEqual(["a", "b"]);
  });
});
