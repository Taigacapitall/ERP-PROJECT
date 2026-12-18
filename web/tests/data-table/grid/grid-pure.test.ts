import { describe, expect, it } from "vitest";

import { filterOps, columnSortable } from "@/components/data-table/grid/capabilities";
import { displayCell, filterValueText } from "@/components/data-table/grid/display";
import { shouldLoadMore } from "@/components/data-table/grid/load-more";
import { HEADER_HEIGHT, layout, ROW_HEIGHT } from "@/components/data-table/grid/metrics";
import { buildQuery, buildView } from "@/components/data-table/grid/model";
import { navigate } from "@/components/data-table/grid/navigation";
import { selectionState, selectRange, toggleAll, toggleRow } from "@/components/data-table/grid/selection";
import { toggleSort } from "@/components/data-table/grid/sort-state";

import { COLUMNS, pick, SERVER_COLUMNS, SERVER_FIELDS, SMALL } from "./fixtures";
import { spaces } from "./harness";

const limits = { rowCount: 10, minColumn: -1, maxColumn: 4, pageSize: 4 };

describe("navigation au clavier (fonction pure)", () => {
  it("flèches : bornées, l'en-tête est la ligne -1, la case de sélection la colonne -1", () => {
    expect(navigate({ row: 0, column: 0 }, "ArrowUp", false, limits)).toEqual({ row: -1, column: 0 });
    expect(navigate({ row: -1, column: 0 }, "ArrowUp", false, limits)).toEqual({ row: -1, column: 0 });
    expect(navigate({ row: 9, column: 4 }, "ArrowDown", false, limits)).toEqual({ row: 9, column: 4 });
    expect(navigate({ row: 2, column: -1 }, "ArrowLeft", false, limits)).toEqual({ row: 2, column: -1 });
    expect(navigate({ row: 2, column: 3 }, "ArrowRight", false, limits)).toEqual({ row: 2, column: 4 });
  });

  it("Début/Fin et Ctrl+Début/Fin, Page haut/bas", () => {
    expect(navigate({ row: 3, column: 2 }, "Home", false, limits)).toEqual({ row: 3, column: -1 });
    expect(navigate({ row: 3, column: 2 }, "End", false, limits)).toEqual({ row: 3, column: 4 });
    expect(navigate({ row: 3, column: 2 }, "Home", true, limits)).toEqual({ row: -1, column: -1 });
    expect(navigate({ row: 3, column: 2 }, "End", true, limits)).toEqual({ row: 9, column: 4 });
    expect(navigate({ row: 3, column: 2 }, "PageDown", false, limits)).toEqual({ row: 7, column: 2 });
    expect(navigate({ row: 8, column: 2 }, "PageDown", false, limits)).toEqual({ row: 9, column: 2 });
    expect(navigate({ row: 3, column: 2 }, "PageUp", false, limits)).toEqual({ row: 0, column: 2 });
    expect(navigate({ row: -1, column: 2 }, "PageUp", false, limits)).toEqual({ row: -1, column: 2 });
  });

  it("tableau vide : seule l'en-tête existe ; touche inconnue : null", () => {
    const empty = { ...limits, rowCount: 0 };
    expect(navigate({ row: -1, column: 0 }, "ArrowDown", false, empty)).toEqual({ row: -1, column: 0 });
    expect(navigate({ row: -1, column: 0 }, "End", true, empty)).toEqual({ row: -1, column: 4 });
    expect(navigate({ row: 0, column: 0 }, "a", false, limits)).toBeNull();
  });
});

describe("état du tri", () => {
  const asc = (columnId: string) => ({ columnId, direction: "asc" as const });
  const desc = (columnId: string) => ({ columnId, direction: "desc" as const });

  it("sans Maj : aucun, croissant, décroissant, aucun ; remplace les autres colonnes", () => {
    expect(toggleSort([], "a", false)).toEqual([asc("a")]);
    expect(toggleSort([asc("a")], "a", false)).toEqual([desc("a")]);
    expect(toggleSort([desc("a")], "a", false)).toEqual([]);
    expect(toggleSort([asc("a"), asc("b")], "b", false)).toEqual([desc("b")]);
    expect(toggleSort([asc("a")], "b", false)).toEqual([asc("b")]);
  });

  it("avec Maj : ajoute, inverse en place, retire ; au plus trois critères", () => {
    expect(toggleSort([asc("a")], "b", true)).toEqual([asc("a"), asc("b")]);
    expect(toggleSort([asc("a"), asc("b")], "a", true)).toEqual([desc("a"), asc("b")]);
    expect(toggleSort([desc("a"), asc("b")], "a", true)).toEqual([asc("b")]);
    const full = [asc("a"), asc("b"), asc("c")];
    expect(toggleSort(full, "d", true)).toEqual(full);
  });
});

describe("sélection de lignes", () => {
  const ids = ["a", "b", "c", "d", "e"];

  it("ne modifie jamais l'ensemble reçu", () => {
    const start: ReadonlySet<string> = new Set(["a"]);
    toggleRow(start, "b");
    selectRange(start, ids, 0, 3);
    toggleAll(start, ids);
    expect([...start]).toEqual(["a"]);
  });

  it("bascule une ligne, une plage (dans les deux sens), toutes les lignes", () => {
    expect([...toggleRow(new Set(), "b")]).toEqual(["b"]);
    expect([...toggleRow(new Set(["b"]), "b")]).toEqual([]);
    expect([...selectRange(new Set(), ids, 3, 1)].sort()).toEqual(["b", "c", "d"]);
    expect(toggleAll(new Set(["a"]), ids).size).toBe(5);
    expect(toggleAll(new Set(ids), ids).size).toBe(0);
  });

  it("toggleAll garde les identifiants hors de la liste affichée", () => {
    expect([...toggleAll(new Set(ids), ["a", "b"])].sort()).toEqual(["c", "d", "e"]);
  });

  it("état : aucune, partielle, toutes", () => {
    expect(selectionState(new Set(), ids)).toBe("none");
    expect(selectionState(new Set(["a"]), ids)).toBe("some");
    expect(selectionState(new Set(ids), ids)).toBe("all");
    expect(selectionState(new Set(["z"]), ids)).toBe("none");
    expect(selectionState(new Set(), [])).toBe("none");
  });
});

describe("chargement à la demande (décision pure)", () => {
  const base = { hasMore: true, loading: false, rowCount: 100, lastIndex: 95, key: "c1", requestedKey: null };

  it("charge quand la fin approche", () => {
    expect(shouldLoadMore(base)).toBe(true);
    expect(shouldLoadMore({ ...base, lastIndex: 10 })).toBe(false);
  });

  it("jamais sans suite, pendant un chargement, pour un curseur déjà demandé, sans ligne", () => {
    expect(shouldLoadMore({ ...base, hasMore: false })).toBe(false);
    expect(shouldLoadMore({ ...base, loading: true })).toBe(false);
    expect(shouldLoadMore({ ...base, requestedKey: "c1" })).toBe(false);
    expect(shouldLoadMore({ ...base, requestedKey: "c0" })).toBe(true);
    expect(shouldLoadMore({ ...base, rowCount: 0, lastIndex: -1 })).toBe(false);
  });
});

describe("modèle d'affichage", () => {
  const rows = SMALL;

  it("local : filtre puis trie par le noyau, totaux sur les lignes affichées", () => {
    const view = buildView(rows, COLUMNS, { sort: [{ columnId: "customer", direction: "desc" }], filters: [{ columnId: "status", op: "eq", value: "paid" }] }, "local", "fr");
    expect(view.error).toBeNull();
    expect(view.rows.map((r) => r.customer)).toEqual(["Echo", "Bravo"]);
    expect(view.totals.map((t) => `${t.columnId}:${t.currency ?? ""}:${t.total}`)).toContain("total:USD:250.50");
  });

  it("serveur : rien n'est appliqué, les lignes gardent l'ordre reçu", () => {
    const state = { sort: [{ columnId: "invoice_date", direction: "asc" as const }], filters: [{ columnId: "status", op: "eq" as const, value: "paid" }] };
    const view = buildView(rows, SERVER_COLUMNS, state, "server", "fr");
    expect(view.rows).toBe(rows);
    expect(view.rows).toHaveLength(6);
  });

  it("local : une erreur du noyau donne un tableau vide et le code, jamais des lignes non filtrées", () => {
    const view = buildView(rows, COLUMNS, { sort: [], filters: [{ columnId: "total", op: "gt", value: "abc" }] }, "local", "fr");
    expect(view.error).toBe("invalid_filter_value");
    expect(view.rows).toEqual([]);
  });

  it("requête : null en local ; celle du noyau en serveur", () => {
    expect(buildQuery("local", { sort: [], filters: [] }, SERVER_FIELDS)).toEqual({ ok: true, value: null });
    const query = buildQuery("server", { sort: [{ columnId: "invoice_date", direction: "desc" }, { columnId: "due_date", direction: "asc" }], filters: [] }, SERVER_FIELDS);
    expect(query).toEqual({ ok: true, value: [["sort", "-invoice_date,due_date"]] });
    expect(buildQuery("server", { sort: [{ columnId: "total", direction: "asc" }], filters: [] }, SERVER_FIELDS)).toEqual({ ok: false, code: "field_not_allowed" });
  });
});

describe("capacités des colonnes", () => {
  const byId = (id: string) => pick(SERVER_COLUMNS, SERVER_COLUMNS.findIndex((column) => column.id === id));

  it("local : triable sauf si `sortable` est faux ; tous les opérateurs du type", () => {
    expect(columnSortable(pick(COLUMNS, 0), "local", [])).toBe(true);
    expect(columnSortable(pick(COLUMNS, 5), "local", [])).toBe(false);
    expect(filterOps(pick(COLUMNS, 0), "local", [])).toContain("empty");
    expect(filterOps(pick(COLUMNS, 4), "local", [])).toContain("between");
    expect(filterOps({ ...pick(COLUMNS, 0), filterable: false }, "local", [])).toEqual([]);
  });

  it("serveur : décidé par les champs D3 ; une colonne inconnue du serveur n'est ni triable ni filtrable", () => {
    expect(columnSortable(byId("invoice_date"), "server", SERVER_FIELDS)).toBe(true);
    expect(columnSortable(byId("number"), "server", SERVER_FIELDS)).toBe(false);
    expect(columnSortable(byId("total"), "server", SERVER_FIELDS)).toBe(false);
    expect(filterOps(byId("total"), "server", SERVER_FIELDS)).toEqual([]);
    expect([...filterOps(byId("number"), "server", SERVER_FIELDS)].sort()).toEqual(["contains", "eq", "startswith"]);
    expect([...filterOps(byId("invoice_date"), "server", SERVER_FIELDS)].sort()).toEqual(["eq", "gt", "gte", "lt", "lte"]);
  });
});

describe("affichage des cellules", () => {
  const total = pick(COLUMNS, 4);

  it("montant avec devise : format Intl, aligné à droite, sans arrondi", () => {
    const cell = displayCell(total, pick(SMALL, 0), "fr");
    expect(spaces(cell.text)).toBe("100,00 $US");
    expect(cell.numeric).toBe(true);
    expect(displayCell(total, pick(SMALL, 0), "en").text).toBe("$100.00");
    expect(displayCell(total, { ...pick(SMALL, 0), total: "12.3456" }, "en").text).toBe("$12.3456");
  });

  it("montant sans devise : décimal sans symbole, jamais une devise inventée", () => {
    const bare = { ...total, currency: undefined };
    expect(spaces(displayCell(bare, pick(SMALL, 1), "fr").text)).toBe("250,50");
    expect(displayCell(bare, pick(SMALL, 1), "en").text).toBe("250.50");
  });

  it("date, liste, vide, valeur illisible", () => {
    expect(displayCell(pick(COLUMNS, 3), pick(SMALL, 0), "fr").text).toBe("10 mars 2026");
    expect(displayCell(pick(COLUMNS, 3), pick(SMALL, 0), "en").text).toBe("Mar 10, 2026");
    expect(displayCell(pick(COLUMNS, 2), pick(SMALL, 0), "fr").text).toBe("Émise");
    expect(displayCell(pick(SERVER_COLUMNS, 3), pick(SMALL, 2), "fr").text).toBe("");
    const broken = displayCell(total, { ...pick(SMALL, 0), total: "abc" }, "fr");
    expect(broken).toMatchObject({ text: "abc", invalid: true });
  });

  it("texte de filtre : valeurs lisibles dans la langue", () => {
    expect(filterValueText(pick(COLUMNS, 2), "paid", "fr")).toBe("Payée");
    expect(filterValueText(pick(COLUMNS, 3), "2026-03-10", "en")).toBe("03/10/2026");
    expect(spaces(filterValueText(total, "1234.50", "fr"))).toBe("1234,50");
  });
});

describe("mise en page", () => {
  it("gabarit des colonnes : case de sélection, largeur fixe ou souple", () => {
    const { template, minWidth } = layout(COLUMNS, true);
    expect(template.startsWith("40px 120px minmax(128px,1fr)")).toBe(true);
    expect(minWidth).toBe(40 + 120 + 5 * 128);
    expect(layout(COLUMNS, false).template.startsWith("120px")).toBe(true);
  });

  it("hauteurs issues de la maquette : ligne 32 px, en-tête 38 px", () => {
    expect(ROW_HEIGHT).toBe(32);
    expect(HEADER_HEIGHT).toBe(38);
  });
});
