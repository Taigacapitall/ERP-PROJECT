// @vitest-environment jsdom
import { act, fireEvent, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import "../../dom-shims";
import { DataTable } from "@/components/data-table";
import type { GridColumn } from "@/components/data-table/grid/types";
import { planColumns, toggleFrozen, toggleHidden } from "@/components/data-table/columns/state";

import { COLUMNS, CUSTOMERS, getRowId, type Customer } from "../edit/fixtures";
import { cellAt, focusCell, press, renderWithI18n, useGridEnvironment } from "../grid/harness";
import { must } from "../must";

useGridEnvironment();

const MANY: readonly GridColumn<Customer>[] = COLUMNS;
const sub = (...ids: string[]) => ids.map((id) => MANY.find((column) => column.id === id)).filter((column): column is GridColumn<Customer> => column !== undefined);

function table(columns: readonly GridColumn<Customer>[], extra: Record<string, unknown> = {}) {
  return (
    <DataTable<Customer> label="Clients" columns={columns} rows={CUSTOMERS} getRowId={getRowId} {...extra} />
  );
}
const gridEl = () => screen.getByRole("grid", { name: "Clients" });

describe("2. clavier et ARIA après masquage ou figement", () => {
  it("aria-colcount et aria-colindex suivent les colonnes affichées", () => {
    const { rerender } = renderWithI18n(table(MANY));
    expect(gridEl().getAttribute("aria-colcount")).toBe("6");
    rerender(table(sub("code", "name", "limit")));
    expect(gridEl().getAttribute("aria-colcount")).toBe("3");
    const headers = within(gridEl()).getAllByRole("columnheader");
    expect(headers.map((cell) => cell.getAttribute("aria-colindex"))).toEqual(["1", "2", "3"]);
    expect(headers.map((cell) => cell.textContent)).toEqual(["Code", "Nom", "Plafond"]);
    const first = within(gridEl()).getAllByRole("row")[1];
    expect(within(must(first)).getAllByRole("gridcell").map((cell) => cell.getAttribute("aria-colindex"))).toEqual(["1", "2", "3"]);
  });

  it("avec des lignes sélectionnables, le rang des colonnes commence à 2", () => {
    renderWithI18n(table(sub("code", "name"), { selectable: true }));
    expect(gridEl().getAttribute("aria-colcount")).toBe("3");
    const headers = within(gridEl()).getAllByRole("columnheader");
    expect(headers.map((cell) => cell.getAttribute("aria-colindex"))).toEqual(["1", "2", "3"]);
  });

  it("la navigation saute les colonnes masquées (elles n'existent plus dans la grille)", () => {
    renderWithI18n(table(sub("code", "limit", "since")));
    focusCell(gridEl(), 0, 0);
    press("ArrowRight");
    expect(document.activeElement).toBe(cellAt(gridEl(), 0, 1));
    expect(document.activeElement?.textContent).toMatch(/1\s?240,00/);
    press("End");
    expect(document.activeElement).toBe(cellAt(gridEl(), 0, 2));
    press("ArrowRight");
    expect(document.activeElement).toBe(cellAt(gridEl(), 0, 2));
  });

  it("le focus survit au masquage de la colonne active : il passe à la plus proche", () => {
    const { rerender } = renderWithI18n(table(MANY));
    focusCell(gridEl(), 1, 2); // « Ville » (vide pour « Étoile du Sud »)
    expect(document.activeElement?.textContent).toBe("");
    rerender(table(MANY.filter((column) => column.id !== "city")));
    // Même ligne ; la colonne à droite de « Ville » (« Statut ») prend le relais.
    const active = document.activeElement;
    expect(active).toBe(cellAt(gridEl(), 1, 2));
    expect(active?.getAttribute("tabindex")).toBe("0");
    expect(active?.textContent).toBe("Actif");
  });

  it("le focus suit sa colonne quand une colonne qui la précède est masquée", () => {
    const { rerender } = renderWithI18n(table(MANY));
    focusCell(gridEl(), 0, 4); // « Plafond »
    rerender(table(MANY.filter((column) => column.id !== "name")));
    expect(document.activeElement).toBe(cellAt(gridEl(), 0, 3));
    expect(within(document.activeElement as HTMLElement).queryByRole("columnheader")).toBeNull();
    expect(document.activeElement?.textContent).toMatch(/1\s?240,00/);
  });

  it("la cellule active suit sa colonne quand une colonne est figée (elle passe devant)", () => {
    const frozen = toggleFrozen(MANY, {}, "limit");
    const { rerender } = renderWithI18n(table(MANY));
    focusCell(gridEl(), 0, 4);
    rerender(table(planColumns(MANY, frozen).displayed));
    expect(document.activeElement).toBe(cellAt(gridEl(), 0, 0));
    expect(document.activeElement?.textContent).toMatch(/1\s?240,00/);
  });

  it("notifie le parent quand la cellule active change de rang", () => {
    const onActiveCellChange = vi.fn();
    const { rerender } = renderWithI18n(table(MANY, { onActiveCellChange }));
    focusCell(gridEl(), 0, 4);
    onActiveCellChange.mockClear();
    rerender(table(MANY.filter((column) => column.id !== "name"), { onActiveCellChange }));
    expect(onActiveCellChange).toHaveBeenCalledWith({ row: 0, column: 3 });
  });

  it("la copie ne prend que les colonnes affichées (E7c)", () => {
    renderWithI18n(table(sub("code", "limit"), { onCommit: () => Promise.resolve([]) }));
    const cell = focusCell(gridEl(), 0, 0);
    fireEvent.keyDown(cell, { key: "ArrowRight", shiftKey: true });
    let copied = "";
    const data = { setData: (_type: string, value: string) => { copied = value; }, getData: () => "" };
    fireEvent.copy(document.activeElement as HTMLElement, { clipboardData: data });
    expect(copied).toBe("CL-001\t1240,00\r\n");
  });
});

describe("2. figement : colonnes collantes", () => {
  it("les premières colonnes sont collantes, avec le décalage cumulé (la case de sélection comprise)", () => {
    const layoutColumns = planColumns(MANY, toggleFrozen(MANY, toggleFrozen(MANY, {}, "code"), "name"));
    const sized = layoutColumns.displayed;
    renderWithI18n(table(sized, { frozenOffsets: layoutColumns.frozenOffsets, selectable: true }));
    const row = must(within(gridEl()).getAllByRole("row")[1]);
    const cells = within(row).getAllByRole("gridcell");
    // 0 : case de sélection ; 1 et 2 : colonnes figées ; 3 : colonne libre.
    expect(cells[0]?.className).toContain("sticky");
    expect(cells[0]?.style.getPropertyValue("left")).toBe("0px");
    expect(cells[1]?.className).toContain("sticky");
    expect(cells[1]?.style.getPropertyValue("left")).toBe("40px");
    expect(cells[2]?.style.getPropertyValue("left")).toBe(`${String(40 + 110)}px`);
    expect(cells[3]?.className).not.toContain("sticky");
    expect(cells[2]?.className).toContain("border-r");
    const header = within(gridEl()).getAllByRole("columnheader");
    expect(header[1]?.className).toContain("sticky");
    expect(header[2]?.style.getPropertyValue("left")).toBe(`${String(40 + 110)}px`);
    expect(header[3]?.className).not.toContain("sticky");
  });

  it("sans colonne figée, rien n'est collant", () => {
    renderWithI18n(table(MANY, { selectable: true }));
    expect(gridEl().querySelector(".sticky:not([role='row'])")).toBeNull();
  });

  it("une ligne sélectionnée garde un fond opaque sur ses cellules figées (le texte défilé ne transparaît pas)", () => {
    const plan = planColumns(MANY, toggleFrozen(MANY, {}, "code"));
    renderWithI18n(table(plan.displayed, { frozenOffsets: plan.frozenOffsets, selectable: true, selection: new Set(["c-1"]) }));
    const row = must(within(gridEl()).getAllByRole("row")[1]);
    expect(within(row).getAllByRole("gridcell")[1]?.className).toContain("bg-selection-fond");
    expect(within(must(within(gridEl()).getAllByRole("row")[2])).getAllByRole("gridcell")[1]?.className).toContain("bg-surface");
  });
});

describe("4. colonnes masquées : filtres, tris et totaux", () => {
  const HIDDEN = MANY.filter((column) => column.id === "city");
  const SHOWN = MANY.filter((column) => column.id !== "city");

  it("un filtre local sur une colonne masquée reste appliqué", () => {
    renderWithI18n(table(SHOWN, { hiddenColumns: HIDDEN, defaultFilters: [{ columnId: "city", op: "eq", value: "Kolwezi" }] }));
    expect(within(gridEl()).getAllByRole("row")).toHaveLength(2); // en-tête + 1 ligne
    expect(gridEl().textContent).toContain("Chez");
  });

  it("sans `hiddenColumns`, le même filtre est refusé (zéro ligne, jamais des lignes non filtrées)", () => {
    renderWithI18n(table(SHOWN, { defaultFilters: [{ columnId: "city", op: "eq", value: "Kolwezi" }] }));
    expect(within(gridEl()).getAllByRole("row")).toHaveLength(1);
    expect(screen.getByRole("alert").textContent).toBe("Colonne inconnue.");
  });

  it("le filtre d'une colonne masquée reste visible et effaçable dans la barre", () => {
    renderWithI18n(table(SHOWN, { hiddenColumns: HIDDEN, defaultFilters: [{ columnId: "city", op: "eq", value: "Kolwezi" }] }));
    const chip = screen.getByRole("button", { name: /Effacer le filtre : Ville/ });
    act(() => {
      fireEvent.click(chip);
    });
    expect(within(gridEl()).getAllByRole("row")).toHaveLength(6);
  });

  it("un tri sur une colonne masquée reste appliqué", () => {
    renderWithI18n(table(SHOWN, { hiddenColumns: HIDDEN, defaultSort: [{ columnId: "city", direction: "desc" }] }));
    const names = within(gridEl()).getAllByRole("row").slice(1).map((row) => within(row).getAllByRole("gridcell")[1]?.textContent);
    // Villes décroissantes : Lubumbashi, Likasi, Kolwezi, Kinshasa, (vide).
    expect(names[0]).toBe("Société Kasaï Négo");
    expect(names[4]).toBe("Étoile du Sud");
  });

  it("les totaux ne portent que sur les colonnes affichées", () => {
    const totalizable = MANY.map((column) => (column.id === "limit" ? { ...column, totalizable: true } : column));
    const shown = totalizable.filter((column) => column.id !== "limit");
    const { rerender } = renderWithI18n(table(totalizable));
    expect(screen.getByRole("group", { name: "Résumé du tableau" }).textContent).toContain("Totaux");
    rerender(table(shown, { hiddenColumns: totalizable.filter((column) => column.id === "limit") }));
    expect(screen.getByRole("group", { name: "Résumé du tableau" }).textContent).not.toContain("Totaux");
  });

  it("masquer une colonne n'émet aucune requête (mode serveur)", () => {
    const onQueryChange = vi.fn();
    const props = { mode: "server", serverFields: [{ name: "name", kind: "string", ops: ["eq"], sortable: true }], onQueryChange } as const;
    const { rerender } = renderWithI18n(table(MANY, props));
    rerender(table(SHOWN, { ...props, hiddenColumns: HIDDEN }));
    rerender(table(MANY, props));
    expect(onQueryChange).not.toHaveBeenCalled();
  });
});

describe("masquer sans toucher au reste", () => {
  it("toggleHidden puis planColumns : même tableau que celui passé à la grille", () => {
    const plan = planColumns(MANY, toggleHidden(MANY, {}, "city"));
    renderWithI18n(table(plan.displayed, { hiddenColumns: plan.hidden }));
    expect(within(gridEl()).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(["Code", "Nom", "Statut", "Plafond", "Depuis"]);
  });
});
