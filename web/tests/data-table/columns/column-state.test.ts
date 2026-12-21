import { describe, expect, it } from "vitest";

import { remapColumnIndex, sameIds } from "@/components/data-table/columns/remap";
import {
  canFreeze,
  canHide,
  clampWidth,
  DEFAULT_FROZEN_WIDTH,
  frozenCount,
  MAX_FROZEN_COLUMNS,
  MAX_RESIZE_WIDTH,
  MIN_RESIZE_WIDTH,
  normalizeLayout,
  planColumns,
  setWidth,
  toggleFrozen,
  toggleHidden,
} from "@/components/data-table/columns/state";
import { hiddenQuery } from "@/components/data-table/columns/hidden";
import type { ColumnLayout } from "@/components/data-table/columns/types";

interface Col {
  readonly id: string;
  readonly width?: number;
  readonly hideable?: boolean;
}
const COLS: readonly Col[] = [{ id: "a", width: 100, hideable: false }, { id: "b" }, { id: "c", width: 80 }, { id: "d" }, { id: "e" }];
const ids = (columns: readonly Col[]) => columns.map((column) => column.id);

describe("1. état des colonnes : largeurs", () => {
  it("borne la largeur entre 60 et 600 px, en entier", () => {
    expect(MIN_RESIZE_WIDTH).toBe(60);
    expect(MAX_RESIZE_WIDTH).toBe(600);
    expect(clampWidth(10)).toBe(60);
    expect(clampWidth(9999)).toBe(600);
    expect(clampWidth(120.6)).toBe(121);
    expect(clampWidth(Number.NaN)).toBe(60);
    expect(clampWidth(Number.POSITIVE_INFINITY)).toBe(60);
  });

  it("setWidth borne, et `null` revient à la largeur déclarée", () => {
    const wide = setWidth(COLS, {}, "b", 5000);
    expect(wide.b?.width).toBe(600);
    expect(setWidth(COLS, wide, "b", null)).toEqual({});
    expect(setWidth(COLS, {}, "inconnue", 200)).toEqual({});
  });

  it("applique la largeur choisie à la colonne affichée sans toucher à l'entrée", () => {
    const layout = setWidth(COLS, {}, "c", 200);
    const before = JSON.stringify(COLS);
    const plan = planColumns(COLS, layout);
    expect(plan.displayed.find((column) => column.id === "c")?.width).toBe(200);
    expect(plan.displayed.find((column) => column.id === "a")?.width).toBe(100);
    expect(JSON.stringify(COLS)).toBe(before);
  });
});

describe("1. état des colonnes : masquage", () => {
  it("masque et réaffiche ; l'ordre déclaré est conservé", () => {
    const hidden = toggleHidden(COLS, {}, "c");
    expect(ids(planColumns(COLS, hidden).displayed)).toEqual(["a", "b", "d", "e"]);
    expect(ids(planColumns(COLS, hidden).hidden)).toEqual(["c"]);
    expect(ids(planColumns(COLS, toggleHidden(COLS, hidden, "c")).displayed)).toEqual(["a", "b", "c", "d", "e"]);
  });

  it("une colonne non masquable ne se masque jamais, même par une mise en page forcée", () => {
    expect(canHide(COLS, {}, "a")).toBe(false);
    expect(toggleHidden(COLS, {}, "a")).toEqual({});
    expect(normalizeLayout(COLS, { a: { hidden: true } }).a).toBeUndefined();
  });

  it("il reste toujours au moins une colonne visible", () => {
    const two = [{ id: "x" }, { id: "y" }];
    const one = toggleHidden(two, {}, "x");
    expect(canHide(two, one, "y")).toBe(false);
    expect(toggleHidden(two, one, "y")).toBe(one);
    // Une mise en page qui masque tout est réparée : la première colonne revient.
    const all = normalizeLayout(two, { x: { hidden: true }, y: { hidden: true } });
    expect(ids(planColumns(two, all).displayed)).toEqual(["x"]);
  });

  it("les colonnes inconnues sont retirées de la mise en page", () => {
    expect(normalizeLayout(COLS, { zzz: { hidden: true }, b: { width: 90 } })).toEqual({ b: { width: 90 } });
  });
});

describe("1. état des colonnes : figement", () => {
  it("fige jusqu'à trois colonnes, figées d'abord, décalages cumulés", () => {
    expect(MAX_FROZEN_COLUMNS).toBe(3);
    let layout: ColumnLayout = {};
    for (const id of ["d", "a", "c"]) layout = toggleFrozen(COLS, layout, id);
    expect(frozenCount(COLS, layout)).toBe(3);
    const plan = planColumns(COLS, layout);
    expect(ids(plan.displayed)).toEqual(["a", "c", "d", "b", "e"]);
    // a : 100, c : 80, d : sans largeur déclarée -> largeur par défaut des colonnes figées.
    expect(plan.frozenOffsets).toEqual([0, 100, 180]);
    expect(plan.displayed.find((column) => column.id === "d")?.width).toBe(DEFAULT_FROZEN_WIDTH);
  });

  it("refuse une quatrième colonne figée et ne change rien", () => {
    let layout: ColumnLayout = {};
    for (const id of ["a", "b", "c"]) layout = toggleFrozen(COLS, layout, id);
    expect(canFreeze(COLS, layout, "d")).toBe(false);
    expect(toggleFrozen(COLS, layout, "d")).toBe(layout);
  });

  it("libère une colonne figée ; masquer une colonne figée la libère", () => {
    const frozen = toggleFrozen(COLS, {}, "b");
    expect(ids(planColumns(COLS, toggleFrozen(COLS, frozen, "b")).displayed)).toEqual(["a", "b", "c", "d", "e"]);
    const hidden = toggleHidden(COLS, frozen, "b");
    expect(frozenCount(COLS, hidden)).toBe(0);
    expect(planColumns(COLS, hidden).frozenOffsets).toEqual([]);
  });

  it("une mise en page forcée avec plus de trois colonnes figées est ramenée à trois", () => {
    const forced = normalizeLayout(COLS, { a: { frozen: true }, b: { frozen: true }, c: { frozen: true }, d: { frozen: true }, e: { frozen: true } });
    expect(frozenCount(COLS, forced)).toBe(3);
  });

  it("la normalisation est idempotente et rend la même référence quand rien ne change", () => {
    const layout = normalizeLayout(COLS, { b: { width: 5, frozen: true }, c: { hidden: true } });
    expect(normalizeLayout(COLS, layout)).toBe(layout);
  });
});

describe("1. cellule active : suivre la colonne par identifiant", () => {
  it("suit la colonne quand les rangs changent", () => {
    expect(remapColumnIndex(["a", "b", "c", "d"], ["a", "c", "d"], 2)).toBe(1);
  });
  it("prend la plus proche, à droite d'abord, quand la colonne disparaît", () => {
    expect(remapColumnIndex(["a", "b", "c", "d"], ["a", "b", "d"], 2)).toBe(2);
    expect(remapColumnIndex(["a", "b", "c"], ["a", "b"], 2)).toBe(1);
    expect(remapColumnIndex(["a", "b"], ["z"], 1)).toBe(0);
  });
  it("laisse la case de sélection (-1) en place et borne un index hors tableau", () => {
    expect(remapColumnIndex(["a"], ["b"], -1)).toBe(-1);
    expect(remapColumnIndex([], ["a", "b"], 5)).toBe(1);
    expect(sameIds(["a"], ["a"])).toBe(true);
    expect(sameIds(["a"], ["b"])).toBe(false);
  });
});

describe("4. filtres et tris sur des colonnes masquées", () => {
  it("sépare ceux qui portent sur une colonne non affichée", () => {
    const query = {
      sort: [{ columnId: "c", direction: "asc" as const }, { columnId: "a", direction: "desc" as const }],
      filters: [{ columnId: "b", op: "eq" as const, value: "x" }, { columnId: "c", op: "empty" as const, value: null }],
    };
    const result = hiddenQuery(["a", "b"], query);
    expect(result.filters.map((filter) => filter.columnId)).toEqual(["c"]);
    expect(result.sort.map((term) => term.columnId)).toEqual(["c"]);
  });
});
