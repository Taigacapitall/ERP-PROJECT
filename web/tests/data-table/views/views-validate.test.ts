import { describe, expect, it } from "vitest";

import { resolveBoot } from "@/components/data-table/views/boot";
import { createLocalViewStore, type StorageLike } from "@/components/data-table/views/local-store";
import { MAX_STORED_BYTES, VIEW_SCHEMA_VERSION, type ViewScope } from "@/components/data-table/views/types";
import { validateLayout, validateQuery, validateViews, type ValidationContext } from "@/components/data-table/views/validate";
import type { ManagedColumn } from "@/components/data-table/columns/types";
import type { ServerField } from "@/components/data-table/core";

import { COLUMNS, type Customer } from "../edit/fixtures";

const COLS: readonly ManagedColumn<Customer>[] = COLUMNS.map((column) => (column.id === "code" ? { ...column, hideable: false } : column));
const FIELDS: readonly ServerField[] = [
  { name: "name", kind: "string", ops: ["eq", "contains"], sortable: true },
  { name: "status", kind: "enum", ops: ["eq", "in"], sortable: true, choices: ["active", "inactive"] },
];
const LOCAL: ValidationContext<Customer> = { columns: COLS, mode: "local", serverFields: [], language: "fr" };
const SERVER: ValidationContext<Customer> = { columns: COLS, mode: "server", serverFields: FIELDS, language: "fr" };
const view = (extra: Record<string, unknown> = {}) => ({ id: "v1", name: "Ma vue", layout: {}, sort: [], filters: [], ...extra });
const doc = (views: unknown[], extra: Record<string, unknown> = {}) => ({ v: VIEW_SCHEMA_VERSION, views, defaultId: null, ...extra });

describe("6. vues, données non fiables : document", () => {
  it("rien de stocké : aucune vue, aucun incident", () => {
    expect(validateViews(undefined, LOCAL)).toEqual({ value: { views: [], defaultId: null }, issues: {} });
  });

  it.each([["une chaîne", "texte"], ["un nombre", 12], ["un tableau", []], ["sans liste de vues", { v: 1 }]])("%s : document écarté, signalé, aucun plantage", (_name, data) => {
    const result = validateViews(data, LOCAL);
    expect(result.value.views).toEqual([]);
    expect(result.issues.document_invalid).toBe(1);
  });

  it("version de schéma inconnue : document écarté, jamais lu au mieux", () => {
    const result = validateViews({ v: 99, views: [view()] }, LOCAL);
    expect(result.value.views).toEqual([]);
    expect(result.issues.version_unknown).toBe(1);
    expect(validateViews({ views: [view()] }, LOCAL).issues.version_unknown).toBe(1);
  });

  it("garde les vues valides et écarte seulement la fautive", () => {
    const result = validateViews(doc([view(), 42, view({ id: "v2", name: "" }), view({ id: "v3", name: "Autre" })]), LOCAL);
    expect(result.value.views.map((item) => item.id)).toEqual(["v1", "v3"]);
    expect(result.issues.view_invalid).toBe(2);
  });

  it("écarte un identifiant illisible, un doublon d'identifiant ou de nom", () => {
    const result = validateViews(doc([view({ id: "../x" }), view(), view({ name: "MA VUE", id: "v9" }), view({ id: "v1", name: "Autre" })]), LOCAL);
    expect(result.value.views.map((item) => item.id)).toEqual(["v1"]);
    expect(result.issues.view_invalid).toBe(1);
    expect(result.issues.view_duplicate).toBe(2);
  });

  it("ne garde pas plus de vues que le plafond", () => {
    const many = Array.from({ length: 30 }, (_, n) => view({ id: `i${String(n)}`, name: `n${String(n)}` }));
    const result = validateViews(doc(many), LOCAL);
    expect(result.value.views).toHaveLength(20);
    expect(result.issues.view_limit).toBe(10);
  });

  it("la vue par défaut doit exister, sinon elle est retirée", () => {
    expect(validateViews(doc([view()], { defaultId: "v1" }), LOCAL).value.defaultId).toBe("v1");
    const orphan = validateViews(doc([view()], { defaultId: "fantôme" }), LOCAL);
    expect(orphan.value.defaultId).toBeNull();
    expect(orphan.issues.setting_invalid).toBe(1);
  });

  it("ne recopie jamais un champ inconnu ni une clé dangereuse", () => {
    const raw = JSON.parse('{"v":1,"views":[{"id":"v1","name":"A","evil":"x","__proto__":{"polluted":true},"layout":{"__proto__":{"hidden":true}},"sort":[],"filters":[]}],"defaultId":null}') as unknown;
    const result = validateViews(raw, LOCAL);
    expect(Object.keys(result.value.views[0] ?? {}).sort()).toEqual(["filters", "id", "layout", "name", "sort"]);
    expect(({} as Record<string, unknown>).polluted).toBeUndefined();
  });
});

describe("6. vues, données non fiables : colonnes, tri, filtres", () => {
  it("écarte une colonne disparue (mise en page, tri, filtre) sans toucher au reste", () => {
    const result = validateViews(
      doc([view({ layout: { fantome: { hidden: true }, name: { width: 200 } }, sort: [{ columnId: "fantome", direction: "asc" }, { columnId: "name", direction: "asc" }], filters: [{ columnId: "fantome", op: "eq", value: "x" }, { columnId: "name", op: "contains", value: "ka" }] })]),
      LOCAL,
    );
    const [kept] = result.value.views;
    expect(kept?.layout).toEqual({ name: { width: 200 } });
    expect(kept?.sort).toEqual([{ columnId: "name", direction: "asc" }]);
    expect(kept?.filters).toEqual([{ columnId: "name", op: "contains", value: "ka" }]);
    expect(result.issues.column_unknown).toBe(3);
  });

  it("filtre invalide pour son type (validateurs d'E7a) : écarté, signalé", () => {
    const query = validateQuery([], [
      { columnId: "limit", op: "gt", value: "abc" },
      { columnId: "since", op: "eq", value: "2026-13-45" },
      { columnId: "status", op: "eq", value: "x" },
      { columnId: "name", op: "gt", value: "a" },
      { columnId: "limit", op: "gt", value: "10.50" },
    ], LOCAL);
    expect(query.value.filters).toEqual([{ columnId: "limit", op: "gt", value: "10.50" }]);
    expect(query.issues.filter_invalid).toBe(4);
  });

  it("forme invalide : opérateur inconnu, valeur d'un mauvais type, tableau trop long", () => {
    const query = validateQuery(
      [{ columnId: "name", direction: "sideways" }, "x", null],
      [{ columnId: "name", op: "regex", value: "a" }, { columnId: "name", op: "eq", value: 5 }, { columnId: "name", op: "in", value: ["a", 2] }, { columnId: "name", op: "in", value: Array.from({ length: 51 }, () => "a") }, "x"],
      LOCAL,
    );
    expect(query.value).toEqual({ sort: [], filters: [] });
    expect(query.issues).toEqual({ sort_invalid: 3, filter_invalid: 5 });
  });

  it("valeur énorme : écartée, pas analysée", () => {
    const huge = "x".repeat(2_000_000);
    const query = validateQuery([], [{ columnId: "name", op: "contains", value: huge }, { columnId: "name", op: "in", value: [huge] }], LOCAL);
    expect(query.value.filters).toEqual([]);
    expect(query.issues.filter_invalid).toBe(2);
  });

  it("tri en double ou au-delà de 3 termes : les derniers sont écartés", () => {
    const query = validateQuery([{ columnId: "name", direction: "asc" }, { columnId: "name", direction: "desc" }, { columnId: "city", direction: "asc" }, { columnId: "code", direction: "asc" }, { columnId: "since", direction: "asc" }], [], LOCAL);
    expect(query.value.sort.map((term) => term.columnId)).toEqual(["name", "city", "code"]);
    expect(query.issues.sort_invalid).toBe(2);
  });

  it("mode serveur : un opérateur local, un champ ou une valeur refusés par D3 sont écartés", () => {
    const query = validateQuery(
      [{ columnId: "city", direction: "asc" }, { columnId: "name", direction: "asc" }],
      [{ columnId: "name", op: "empty", value: null }, { columnId: "city", op: "eq", value: "x" }, { columnId: "status", op: "eq", value: "inconnu" }, { columnId: "status", op: "in", value: ["active", "inactive"] }],
      SERVER,
    );
    expect(query.value.sort).toEqual([{ columnId: "name", direction: "asc" }]);
    expect(query.value.filters).toEqual([{ columnId: "status", op: "in", value: ["active", "inactive"] }]);
    expect(query.issues).toEqual({ sort_invalid: 1, filter_invalid: 3 });
  });

  it("mise en page : types invalides écartés champ par champ, largeurs bornées, colonne non masquable protégée", () => {
    const result = validateLayout({ name: { width: "large", hidden: true }, city: { width: 9999, frozen: true }, code: { hidden: true }, status: 12, since: { width: Number.NaN } }, COLS);
    expect(result.value).toEqual({ name: { hidden: true }, city: { width: 600, frozen: true } });
    expect(result.issues.setting_invalid).toBe(3);
    expect(validateLayout("x", COLS).issues.document_invalid).toBe(1);
  });
});

function memory(overrides: Partial<StorageLike> = {}): StorageLike & { readonly data: Map<string, string> } {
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
    ...overrides,
  };
}
const SCOPE: ViewScope = { entreprise: "acme", utilisateur: "u1", table: "customers" };

describe("6. stockage : jamais de plantage, signalement clair", () => {
  it("JSON corrompu : lecture signalée « illisible »", async () => {
    const area = memory();
    const store = createLocalViewStore({ persistent: () => area, session: () => area });
    area.data.set(`vorpal.table.views.v1:acme:u1:customers`, "{pas du json");
    area.data.set(`vorpal.table.layout.v1:acme:u1:customers`, "[[[");
    expect((await store.loadViews(SCOPE)).problem).toBe("unreadable");
    expect((await store.loadLayout(SCOPE)).problem).toBe("unreadable");
  });

  it("document trop gros : non analysé", async () => {
    const area = memory();
    area.data.set(`vorpal.table.views.v1:acme:u1:customers`, "x".repeat(MAX_STORED_BYTES + 1));
    const store = createLocalViewStore({ persistent: () => area, session: () => area });
    expect(await store.loadViews(SCOPE)).toEqual({ data: undefined, problem: "too_large" });
  });

  it("version de mise en page inconnue : signalée, jamais lue", async () => {
    const area = memory();
    area.data.set(`vorpal.table.layout.v1:acme:u1:customers`, JSON.stringify({ v: 7, columns: { name: { hidden: true } } }));
    const store = createLocalViewStore({ persistent: () => area, session: () => area });
    expect(await store.loadLayout(SCOPE)).toEqual({ data: undefined, problem: "unknown_version" });
  });

  it("quota dépassé : écriture refusée avec le code « quota »", async () => {
    const full = memory({
      setItem: () => {
        throw new DOMException("plein", "QuotaExceededError");
      },
    });
    const store = createLocalViewStore({ persistent: () => full, session: () => full });
    expect(await store.saveViews(SCOPE, { views: [], defaultId: null })).toBe("quota");
    expect(await store.saveLayout(SCOPE, {})).toBe("quota");
  });

  it("stockage indisponible (absent ou qui lève une exception) : « indisponible », sans exception", async () => {
    const absent = createLocalViewStore({ persistent: () => null, session: () => null });
    expect((await absent.loadViews(SCOPE)).problem).toBe("unavailable");
    expect(await absent.saveViews(SCOPE, { views: [], defaultId: null })).toBe("unavailable");
    const hostile = memory({
      getItem: () => {
        throw new Error("SecurityError");
      },
      setItem: () => {
        throw new Error("SecurityError");
      },
    });
    const store = createLocalViewStore({ persistent: () => hostile, session: () => hostile });
    expect((await store.loadLayout(SCOPE)).problem).toBe("unavailable");
    expect(await store.saveLayout(SCOPE, {})).toBe("unavailable");
    await expect(store.clear({ entreprise: "acme", utilisateur: "u1" })).resolves.toBeUndefined();
  });

  it("écriture trop grosse : refusée avant d'écrire", async () => {
    const area = memory();
    const store = createLocalViewStore({ persistent: () => area, session: () => area });
    const huge = { views: [{ id: "a", name: "x".repeat(MAX_STORED_BYTES), layout: {}, sort: [], filters: [] }], defaultId: null };
    expect(await store.saveViews(SCOPE, huge)).toBe("too_large");
    expect(area.data.size).toBe(0);
  });

  it("le point de départ reste utilisable avec n'importe quelle donnée : valeurs par défaut de l'écran", () => {
    const boot = resolveBoot({ data: undefined, problem: "unreadable" }, { data: "n'importe quoi", problem: null }, LOCAL, { sort: [{ columnId: "name", direction: "asc" }], filters: [] });
    expect(boot.sort).toEqual([{ columnId: "name", direction: "asc" }]);
    expect(boot.views.views).toEqual([]);
    expect(boot.storage).toBe("unreadable");
    expect(boot.dropped).toBe(1);
  });

  it("une vue par défaut l'emporte sur la mise en page mémorisée et sur les réglages de l'écran", () => {
    const stored = doc([view({ layout: { city: { hidden: true } }, filters: [{ columnId: "name", op: "contains", value: "ka" }] })], { defaultId: "v1" });
    const boot = resolveBoot({ data: { name: { width: 300 } }, problem: null }, { data: stored, problem: null }, LOCAL, { sort: [], filters: [] });
    expect(boot.appliedViewId).toBe("v1");
    expect(boot.layout).toEqual({ city: { hidden: true } });
    expect(boot.filters).toHaveLength(1);
  });
});
