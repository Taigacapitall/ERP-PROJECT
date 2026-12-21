import { describe, expect, it } from "vitest";

import { createLocalViewStore, STORAGE_PREFIX, type StorageLike } from "@/components/data-table/views/local-store";
import type { ViewScope, ViewsDocument } from "@/components/data-table/views/types";

function memory(): StorageLike & { readonly data: Map<string, string> } {
  const data = new Map<string, string>();
  return {
    data,
    get length() {
      return data.size;
    },
    key: (index) => [...data.keys()][index] ?? null,
    getItem: (key) => data.get(key) ?? null,
    setItem: (key, value) => {
      data.set(key, value);
    },
    removeItem: (key) => {
      data.delete(key);
    },
  };
}

const DOC = (name: string): ViewsDocument => ({ views: [{ id: "v1", name, layout: {}, sort: [], filters: [{ columnId: "name", op: "eq", value: `secret de ${name}` }] }], defaultId: "v1" });
const at = (entreprise: string, utilisateur: string, table = "customers"): ViewScope => ({ entreprise, utilisateur, table });
const names = async (store: ReturnType<typeof createLocalViewStore>, scope: ViewScope) => {
  const { data } = await store.loadViews(scope);
  return data === undefined ? null : ((data as { views: { name: string }[] }).views.map((view) => view.name));
};

describe("7. isolation du stockage", () => {
  it("deux entreprises et deux utilisateurs sur le même navigateur ne voient jamais les vues l'un de l'autre", async () => {
    const local = memory();
    const session = memory();
    const store = createLocalViewStore({ persistent: () => local, session: () => session });
    const scopes = [at("acme", "u1"), at("acme", "u2"), at("gamma", "u1"), at("gamma", "u2")];
    for (const scope of scopes) await store.saveViews(scope, DOC(`${scope.entreprise}-${scope.utilisateur}`));
    for (const scope of scopes) expect(await names(store, scope)).toEqual([`${scope.entreprise}-${scope.utilisateur}`]);
    expect(await names(store, at("acme", "u3"))).toBeNull();
    expect(await names(store, at("delta", "u1"))).toBeNull();
    // Chaque table a aussi son espace.
    expect(await names(store, at("acme", "u1", "invoices"))).toBeNull();
  });

  it("des identifiants à séparateurs ne peuvent pas se confondre (acme:u1 + x  ≠  acme + u1:x)", async () => {
    const area = memory();
    const store = createLocalViewStore({ persistent: () => area, session: () => area });
    await store.saveViews(at("a:b", "c"), DOC("premier"));
    await store.saveViews(at("a", "b:c"), DOC("second"));
    expect(await names(store, at("a:b", "c"))).toEqual(["premier"]);
    expect(await names(store, at("a", "b:c"))).toEqual(["second"]);
  });

  it("la mise en page est isolée de la même façon", async () => {
    const area = memory();
    const store = createLocalViewStore({ persistent: () => area, session: () => memory() });
    await store.saveLayout(at("acme", "u1"), { name: { width: 200 } });
    expect((await store.loadLayout(at("acme", "u1"))).data).toEqual({ name: { width: 200 } });
    expect((await store.loadLayout(at("acme", "u2"))).data).toBeUndefined();
    expect((await store.loadLayout(at("gamma", "u1"))).data).toBeUndefined();
  });

  it("5a. la mise en page ne contient jamais de valeur de filtre ni de tri", async () => {
    const area = memory();
    const store = createLocalViewStore({ persistent: () => area, session: () => memory() });
    await store.saveLayout(at("acme", "u1"), { name: { width: 200, hidden: true, frozen: false } });
    const stored = [...area.data.values()].join("");
    expect(stored).not.toMatch(/filters|sort|secret|value/);
  });

  it("5b. rétention « session » par défaut : les vues nommées vont dans sessionStorage, la mise en page dans localStorage", async () => {
    const local = memory();
    const session = memory();
    const store = createLocalViewStore({ persistent: () => local, session: () => session });
    expect(store.retention).toBe("session");
    await store.saveViews(at("acme", "u1"), DOC("a"));
    await store.saveLayout(at("acme", "u1"), { name: { width: 200 } });
    expect([...session.data.keys()].some((key) => key.includes(".views."))).toBe(true);
    expect([...local.data.keys()].some((key) => key.includes(".views."))).toBe(false);
    expect([...local.data.keys()].some((key) => key.includes(".layout."))).toBe(true);
  });

  it("rétention « persistante » : les vues nommées vont dans localStorage", async () => {
    const local = memory();
    const session = memory();
    const store = createLocalViewStore({ retention: "persistante", persistent: () => local, session: () => session });
    await store.saveViews(at("acme", "u1"), DOC("a"));
    expect(store.retention).toBe("persistante");
    expect([...local.data.keys()].some((key) => key.includes(".views."))).toBe(true);
    expect(session.data.size).toBe(0);
  });

  it("déconnexion : clear efface TOUTES les vues nommées de cet utilisateur dans cette entreprise, dans les deux zones, et rien d'autre", async () => {
    const local = memory();
    const session = memory();
    const mine = createLocalViewStore({ retention: "persistante", persistent: () => local, session: () => session });
    const older = createLocalViewStore({ persistent: () => local, session: () => session });
    await mine.saveViews(at("acme", "u1", "customers"), DOC("a"));
    await mine.saveViews(at("acme", "u1", "invoices"), DOC("b"));
    await older.saveViews(at("acme", "u1", "payments"), DOC("c"));
    await mine.saveViews(at("acme", "u2", "customers"), DOC("autre utilisateur"));
    await mine.saveViews(at("gamma", "u1", "customers"), DOC("autre entreprise"));
    await mine.saveLayout(at("acme", "u1", "customers"), { name: { width: 200 } });
    await mine.clear({ entreprise: "acme", utilisateur: "u1" });
    expect(await names(mine, at("acme", "u1", "customers"))).toBeNull();
    expect(await names(mine, at("acme", "u1", "invoices"))).toBeNull();
    expect(await names(older, at("acme", "u1", "payments"))).toBeNull();
    expect(await names(mine, at("acme", "u2", "customers"))).toEqual(["autre utilisateur"]);
    expect(await names(mine, at("gamma", "u1", "customers"))).toEqual(["autre entreprise"]);
    expect((await mine.loadLayout(at("acme", "u1", "customers"))).data).toEqual({ name: { width: 200 } });
  });

  it("clear n'efface pas les clés d'autres applications du même domaine", async () => {
    const local = memory();
    local.setItem("vorpal.device", "abcdefgh12");
    local.setItem("autre", "x");
    const store = createLocalViewStore({ persistent: () => local, session: () => memory() });
    await store.saveViews(at("acme", "u1"), DOC("a"));
    await store.clear({ entreprise: "acme", utilisateur: "u1" });
    expect(local.getItem("vorpal.device")).toBe("abcdefgh12");
    expect(local.getItem("autre")).toBe("x");
    expect([...local.data.keys()].every((key) => !key.startsWith(`${STORAGE_PREFIX}.views`))).toBe(true);
  });
});
