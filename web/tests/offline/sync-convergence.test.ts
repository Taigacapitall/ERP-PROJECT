// J5 : deux postes et un serveur simulé, pannes tirées d'une graine consignée. Vraie file, vrai envoi, vrai cache.
import {
  checkIntegrity,
  createMemoryStore,
  createOfflineCache,
  createWriteQueue,
  rightsFingerprint,
  synchronize,
  type CachedRow,
  type ListName,
  type LocalStore,
  type OperationKind,
  type QueueStore,
  type SyncSource,
} from "@vorpal/offline-core";
import { describe, expect, it, vi } from "vitest";

import type { ApiClient } from "@/api/client";
import { ApiProblem } from "@/api/problem";
import { createSender } from "@/offline/queue/sender";

const SEEDS = Array.from({ length: 40 }, (_, n) => 58_000 + n);
const TYPES = { customers: "customer", invoices: "invoice", payments: "payment" } as const;
type Table = keyof typeof TYPES;
type Body = Record<string, unknown>;

function random(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t ^= t + Math.imul(t ^ (t >>> 7), 61 | t);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function createServer() {
  const tables: Record<Table, Map<string, number>> = { customers: new Map(), invoices: new Map(), payments: new Map() };
  const log: { seq: number; list: Table; id: string; op: "upsert" | "delete"; version: number }[] = [];
  const keys = new Set<string>();
  const created = new Map<string, number>();
  let seq = 0;
  let horizon = 0;
  let generation = 0;
  const note = (list: Table, id: string, op: "upsert" | "delete", version: number) => log.push({ seq: ++seq, list, id, op, version });
  const rows = (list: Table): CachedRow[] => [...tables[list]].map(([id, version]) => ({ id, version, sort: "2026-12-01", data: { id, version } }));
  return {
    tables,
    rows,
    created,
    create(list: Table, id: string, key: string, body: Body): ApiProblem | null {
      if (keys.has(key)) return null; // rejeu : réponse d'origine
      if (body.bad === true) return new ApiProblem(422, "business_rule");
      if (typeof body.customer_id === "string" && !tables.customers.has(body.customer_id)) return new ApiProblem(422, "unknown_customer");
      if (created.has(id)) return new ApiProblem(409, "conflict");
      keys.add(key);
      created.set(id, 1);
      tables[list].set(id, 1);
      note(list, id, "upsert", 1);
      return null;
    },
    /** Modification ou suppression faite directement au serveur. */
    mutate(list: Table, id: string, remove: boolean) {
      const version = (tables[list].get(id) ?? 0) + 1;
      if (remove) tables[list].delete(id);
      else tables[list].set(id, version);
      note(list, id, remove ? "delete" : "upsert", version);
    },
    compact: () => {
      horizon = seq;
      generation += 1;
    },
    changes(cursor: string | null) {
      // Curseur « génération:position », comme le serveur D7 (stale_reason).
      const [issued, after] = cursor === null ? [generation, 0] : (cursor.split(":").map(Number) as [number, number]);
      if (cursor !== null && issued !== generation && after < horizon) throw new ApiProblem(410, "cursor_expired");
      const found = log.filter((entry) => entry.seq > after);
      const page = found.slice(0, 3);
      return {
        items: page.map((e) => ({ entity_type: TYPES[e.list], id: e.id, op: e.op, version: e.version, updated_at: "", href: `${e.list}/${e.id}` })),
        next_cursor: `${String(generation)}:${String(found.length > 3 ? page.at(-1)?.seq : seq)}`,
        has_more: found.length > 3,
      };
    },
  };
}
type Server = ReturnType<typeof createServer>;

/** Le canal d'un poste : requête perdue, réponse perdue après application, ou normal. */
interface Link {
  readonly server: Server;
  readonly fault: () => "none" | "request" | "response";
}

function call<T>(link: Link, work: () => T): T {
  const fault = link.fault();
  if (fault === "request") throw new ApiProblem(0, "network_error");
  const result = work();
  if (fault === "response") throw new ApiProblem(0, "network_error");
  return result;
}

vi.mock("@/features/ventes/api", () => {
  const post = (list: Table) => (link: Link, args: { id: string; idempotencyKey: string; payload: Body }) => {
    try {
      const problem = call(link, () => link.server.create(list, args.id, args.idempotencyKey, args.payload));
      return Promise.resolve(problem === null ? { ok: true } : { ok: false, problem });
    } catch (error) {
      return Promise.resolve({ ok: false, problem: error });
    }
  };
  const get = (list: Table) => async (link: Link, id: string) => {
    await Promise.resolve();
    return call(link, () => {
      if (!link.server.tables[list].has(id)) throw new ApiProblem(404, "not_found");
      return {};
    });
  };
  return {
    createCustomer: post("customers"),
    createDraftInvoice: post("invoices"),
    createPayment: post("payments"),
    getCustomer: get("customers"),
    getInvoice: get("invoices"),
  };
});

/** Écriture sur l'appareil qui échoue : rien n'est écrit (transaction annulée), comme IndexedDB ou SQLite. */
function flaky<S extends LocalStore | QueueStore>(store: S, fails: () => boolean): S {
  const update = store.update.bind(store) as (change: (current: unknown) => unknown) => Promise<void>;
  return { ...store, update: (change: (current: unknown) => unknown) => (fails() ? Promise.reject(new Error("crash")) : update(change)) };
}

function queueMemory(): QueueStore {
  let value: string | null = null;
  return {
    read: () => Promise.resolve(value === null ? null : (JSON.parse(value) as unknown)),
    update: (change) => {
      value = JSON.stringify(change(value === null ? null : (JSON.parse(value) as unknown)));
      return Promise.resolve();
    },
  };
}

async function simulate(seed: number) {
  const next = random(seed);
  const pick = <T>(items: readonly T[]) => items[Math.floor(next() * items.length)] as T;
  const server = createServer();
  let chaos = true;
  let time = 1_000;
  const now = () => time;
  const stats = { lost: 0, crashes: 0, restarts: 0, expired: 0 };
  const link: Link = {
    server,
    fault: () => {
      const x = next();
      if (!chaos || x > 0.3) return "none";
      stats.lost += 1;
      return x < 0.15 ? "request" : "response";
    },
  };
  const crash = () => {
    const hit = chaos && next() < 0.08;
    if (hit) stats.crashes += 1;
    return hit;
  };

  const posts = await Promise.all(
    ["p1", "p2"].map(async (name) => {
      const owner = { userId: name, companyId: "c1" };
      const queueStore = flaky(queueMemory(), crash);
      const cacheStore = flaky(createMemoryStore(), crash);
      const source: SyncSource = {
        changes: async (cursor) => {
          await Promise.resolve();
          return call(link, () => server.changes(cursor));
        },
        read: async (e) => {
          await Promise.resolve();
          const [list, id] = e.href.split("/") as [Table, string];
          return call(link, () => server.rows(list).find((row) => row.id === id) ?? null);
        },
        isExpiredCursor: (error) => error instanceof ApiProblem && error.code === "cursor_expired",
        fetchList: async (list: ListName) => {
          await Promise.resolve();
          return call(link, () => (list === "unpaid" ? [] : server.rows(list)));
        },
        summaries: () => Promise.resolve({}),
      };
      const boot = () => ({
        queue: createWriteQueue(queueStore, { now, holder: `${name}-${String(time)}` }),
        cache: createOfflineCache(cacheStore, { now }),
      });
      const post = { owner, source, boot, ...boot(), wanted: new Set<string>() };
      chaos = false;
      await post.cache.open({ ...owner, rights: rightsFingerprint("r", []) }, { userName: name, companySlug: "a", companyName: "A", permissions: [] });
      for (const list of Object.keys(TYPES) as Table[]) await post.cache.record(owner, list, [], true);
      chaos = true;
      return post;
    }),
  );
  const flush = (post: (typeof posts)[number]) => {
    const api = {
      ...link,
      http: {
        GET: async (_path: string, options: { params: { path: { payment_id: string } } }) => {
          await Promise.resolve();
          return call(link, () => {
            if (!server.tables.payments.has(options.params.path.payment_id)) throw new ApiProblem(404, "not_found");
            return {};
          });
        },
      },
    };
    return post.queue.flush(post.owner, createSender(api as unknown as ApiClient, () => true));
  };

  let serial = 0;
  for (let step = 0; step < 150; step += 1) {
    time += 60_000;
    const post = pick(posts);
    const action = next();
    if (action < 0.3) {
      const kind = pick<OperationKind>(["customer.create", "payment.create", "invoice.draft"]);
      const id = `${post.owner.userId}-${String(++serial)}`;
      const known = [...server.tables.customers.keys(), ...[...post.wanted].filter((w) => w.startsWith("c:")).map((w) => w.slice(2))];
      if (kind !== "customer.create" && known.length === 0) continue;
      const body: Body = { ...(kind === "customer.create" ? {} : { customer_id: pick(known) }), ...(next() < 0.08 ? { bad: true } : {}) };
      const added = await post.queue.add({ kind, entityId: id, idempotencyKey: `k-${id}`, owner: post.owner, body, label: id, sent: false });
      if (added === "added") post.wanted.add(kind === "customer.create" ? `c:${id}` : `o:${id}`);
    } else if (action < 0.55) {
      await flush(post);
    } else if (action < 0.75) {
      await synchronize(post.cache, post.source, post.owner);
    } else if (action < 0.85) {
      const list = pick(Object.keys(TYPES) as Table[]);
      const ids = [...server.tables[list].keys()];
      if (ids.length > 0) server.mutate(list, pick(ids), list !== "customers" && next() < 0.4);
    } else if (action < 0.92) {
      stats.restarts += 1;
      Object.assign(post, post.boot());
    } else if (action < 0.95) {
      stats.expired += 1;
      server.compact();
      server.mutate("customers", `srv-${String(++serial)}`, false);
      server.compact();
    }
  }

  // Le réseau revient : chaque poste vide sa file puis se synchronise.
  chaos = false;
  for (let round = 0; round < 3; round += 1) {
    for (const post of posts) {
      time += 3_600_000;
      await post.queue.hurry();
      await flush(post);
      expect(await synchronize(post.cache, post.source, post.owner), `graine ${String(seed)}`).toBe("done");
    }
  }
  return { server, posts, stats };
}

describe("J5 : convergence à deux postes", () => {
  it.each(SEEDS)("graine %i : convergence, aucun doublon, aucune perte", async (seed) => {
    const { server, posts } = await simulate(seed);
    for (const post of posts) {
      const state = await post.cache.read();
      for (const list of Object.keys(TYPES) as Table[]) {
        const local = state?.lists[list]?.rows.map((row) => `${row.id}@${String(row.version)}`).sort();
        expect(local, list).toEqual(server.rows(list).map((row) => `${row.id}@${String(row.version)}`).sort());
      }
      expect((await checkIntegrity(post.cache, post.source, post.owner)).status).toBe("clean");
      const view = await post.queue.view();
      const waiting = new Set(view.operations.map((op) => op.entityId));
      // Rien ne reste « en attente » sans raison : « à revoir », ou bloqué par un client « à revoir ».
      const review = new Set(view.operations.filter((op) => op.status === "review").map((op) => op.entityId));
      for (const op of view.operations) expect(review.has(op.entityId) || review.has(String(op.body.customer_id))).toBe(true);
      // Aucune perte : chaque saisie acceptée est sur le serveur OU encore dans la file (jamais ni l'un ni l'autre).
      for (const wanted of post.wanted) {
        const id = wanted.slice(2);
        expect(server.created.has(id) || waiting.has(id), `perte ${id}`).toBe(true);
      }
    }
  });

  it("un cache altéré est détecté puis réparé, la file n'est pas touchée", async () => {
    const { server, posts } = await simulate(58_000);
    const post = posts[0] as (typeof posts)[number];
    server.mutate("customers", "hors-flux", false);
    const state = await post.cache.read();
    await post.cache.record(post.owner, "payments", [{ id: "fantome", version: 1, sort: "2026-12-01", data: {} }], false);
    const before = await post.queue.view();
    await post.cache.applySync(String(state?.epoch), { upserts: [], removals: [], cursor: "999:10000", caughtUp: true, derivedStale: false });
    const report = await checkIntegrity(post.cache, post.source, post.owner);
    expect(report.status).toBe("repaired");
    expect(report.differences.flatMap((d) => d.missing)).toContain("hors-flux");
    expect(report.differences.flatMap((d) => d.extra)).toContain("fantome");
    expect((await post.queue.view()).operations).toEqual(before.operations);
  });
});
