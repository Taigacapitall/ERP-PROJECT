// @vitest-environment jsdom
import { act, fireEvent, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import "../../dom-shims";
import { DataTable } from "@/components/data-table";
import type { GridColumn } from "@/components/data-table/grid/types";
import { fr } from "@/i18n/locales/fr";

import { COLUMNS, makeInvoices, type Invoice } from "./fixtures";
import { cellAt, focusCell, renderWithI18n, scrollGrid, settle, useGridEnvironment } from "./harness";

useGridEnvironment();
const getRowId = (row: Invoice) => row.id;
const grid = () => screen.getByRole("grid", { name: "Factures" });
const mounted = () => within(grid()).getAllByRole("row");
const indexes = () => mounted().slice(1).map((row) => Number(row.getAttribute("aria-rowindex")));

describe("virtualisation", () => {
  const rows = makeInvoices(10_000);

  it("10 000 lignes : moins de 40 lignes montées ; le défilement déplace la fenêtre", async () => {
    renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={rows} getRowId={getRowId} />);
    expect(mounted().length).toBeLessThan(40);
    expect(grid().getAttribute("aria-rowcount")).toBe("10001");
    expect(indexes()[0]).toBe(2);
    scrollGrid(grid(), 32 * 5000);
    await settle();
    expect(mounted().length).toBeLessThan(40);
    expect(Math.min(...indexes())).toBeGreaterThan(4990);
    expect(Math.max(...indexes())).toBeLessThan(5030);
  });

  it("la ligne active reste montée, garde le focus et son index absolu", async () => {
    const { container } = renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={rows} getRowId={getRowId} />);
    const active = focusCell(container, 3, 0);
    scrollGrid(grid(), 32 * 5000);
    await settle();
    expect(cellAt(container, 3, 0)).toBe(active);
    expect(document.activeElement).toBe(active);
    expect(active.closest('[role="row"]')?.getAttribute("aria-rowindex")).toBe("5");
    expect(mounted().length).toBeLessThan(40);
    scrollGrid(grid(), 0);
    await settle();
    expect(document.activeElement).toBe(active);
  });
});

describe("ordre de tabulation", () => {
  it("une seule cellule à tabindex 0, qui suit la cellule active", () => {
    const { container } = renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={makeInvoices(30)} getRowId={getRowId} />);
    const stops = () => Array.from(container.querySelectorAll('[tabindex="0"]'));
    expect(stops()).toHaveLength(1);
    expect(stops()[0]).toBe(cellAt(container, -1, 0));
    const next = focusCell(container, 2, 1);
    expect(stops()).toEqual([next]);
    fireEvent.keyDown(next, { key: "ArrowRight" });
    expect(stops()).toEqual([cellAt(container, 2, 2)]);
  });
});

describe("pas de re-rendu global", () => {
  it("cocher une ligne ne refait le rendu que de cette ligne", () => {
    let renders = 0;
    const columns: GridColumn<Invoice>[] = COLUMNS.map((column) =>
      column.id === "customer"
        ? {
            ...column,
            cell: ({ text }) => {
              renders += 1;
              return text;
            },
          }
        : column,
    );
    const rows = makeInvoices(200);
    renderWithI18n(<DataTable label="Factures" columns={columns} rows={rows} getRowId={getRowId} selectable />);
    const visible = mounted().length - 1;
    expect(renders).toBeGreaterThanOrEqual(visible);
    renders = 0;
    act(() => {
      fireEvent.click(screen.getByRole("checkbox", { name: fr.dataTable.selectRow.replace("{{row}}", "3") }));
    });
    expect(renders).toBeGreaterThan(0);
    expect(renders).toBeLessThanOrEqual(2);
    expect(renders).toBeLessThan(visible / 2);
  });
});
