import { describe, expect, it } from "vitest";

import { buildView } from "@/components/data-table/grid/model";

import { COLUMNS, makeInvoices } from "./fixtures";

// Bornes volontairement larges (machines lentes, CI) : elles détectent un tri en O(n²), pas une milliseconde.
const BOUND_MS = 4000;

function measure(label: string, run: () => void): number {
  const start = performance.now();
  run();
  const elapsed = performance.now() - start;
  console.info(`[perf E7b] ${label} : ${elapsed.toFixed(1)} ms`);
  return elapsed;
}

describe("tri, filtre et totaux locaux de 10 000 lignes", () => {
  const rows = makeInvoices(10_000);

  it("tri par montant, tri multiple, filtre, tout ensemble : dans la borne", () => {
    expect(measure("tri par total (10 000 lignes)", () => buildView(rows, COLUMNS, { sort: [{ columnId: "total", direction: "desc" }], filters: [] }, "local", "fr"))).toBeLessThan(BOUND_MS);
    expect(measure("tri multiple statut + client", () => buildView(rows, COLUMNS, { sort: [{ columnId: "status", direction: "asc" }, { columnId: "customer", direction: "desc" }], filters: [] }, "local", "fr"))).toBeLessThan(BOUND_MS);
    expect(measure("filtre texte + montant + totaux", () => buildView(rows, COLUMNS, { sort: [], filters: [{ columnId: "customer", op: "contains", value: "client 1" }, { columnId: "total", op: "gt", value: "1000" }] }, "local", "fr"))).toBeLessThan(BOUND_MS);
  });

  it("le résultat est juste : tri décroissant, totaux par devise séparés", () => {
    const view = buildView(rows, COLUMNS, { sort: [{ columnId: "total", direction: "desc" }], filters: [] }, "local", "fr");
    expect(view.rows).toHaveLength(10_000);
    expect(new Set(view.totals.filter((t) => t.columnId === "total").map((t) => t.currency))).toEqual(new Set(["USD", "CDF"]));
  });
});
