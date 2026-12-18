// @vitest-environment jsdom
import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import "../../dom-shims";
import { DataTable } from "@/components/data-table";
import type { GridColumn } from "@/components/data-table/grid/types";
import { en } from "@/i18n/locales/en";
import { fr } from "@/i18n/locales/fr";

import { COLUMNS, pick, SERVER_COLUMNS, SERVER_FIELDS, SMALL, type Invoice } from "./fixtures";
import { columnTexts, renderWithI18n, spaces, useGridEnvironment } from "./harness";

useGridEnvironment();
const getRowId = (row: Invoice) => row.id;
const grid = () => screen.getByRole("grid", { name: "Factures" });

describe("structure ARIA", () => {
  it("grille, compteurs, en-têtes et lignes aux index absolus (en-tête = 1)", () => {
    renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} />);
    expect(grid().getAttribute("aria-colcount")).toBe("6");
    expect(grid().getAttribute("aria-rowcount")).toBe("7");
    expect(grid().hasAttribute("aria-multiselectable")).toBe(false);
    const rows = within(grid()).getAllByRole("row");
    expect(rows.map((row) => row.getAttribute("aria-rowindex"))).toEqual(["1", "2", "3", "4", "5", "6", "7"]);
    const headers = within(grid()).getAllByRole("columnheader");
    expect(headers.map((header) => header.getAttribute("aria-colindex"))).toEqual(["1", "2", "3", "4", "5", "6"]);
    expect(headers.map((header) => header.textContent)).toEqual(COLUMNS.map((column) => column.header));
    expect(within(rows[1] as HTMLElement).getAllByRole("gridcell")[0]?.getAttribute("aria-colindex")).toBe("1");
  });

  it("avec sélection : une colonne de plus, aria-multiselectable, index décalés", () => {
    renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} selectable />);
    expect(grid().getAttribute("aria-colcount")).toBe("7");
    expect(grid().getAttribute("aria-multiselectable")).toBe("true");
    const headers = within(grid()).getAllByRole("columnheader");
    expect(headers[0]?.getAttribute("aria-colindex")).toBe("1");
    expect(headers[1]?.textContent).toBe("Numéro");
    expect(headers[1]?.getAttribute("aria-colindex")).toBe("2");
  });
});

describe("compteurs", () => {
  const server = (extra: object) => (
    <DataTable label="Factures" mode="server" serverFields={SERVER_FIELDS} columns={SERVER_COLUMNS} rows={SMALL} getRowId={getRowId} {...extra} />
  );
  const footer = () => within(screen.getByRole("group", { name: fr.dataTable.footer.label }));

  it("total inconnu : -1 ; lignes chargées annoncées", () => {
    renderWithI18n(server({ hasMore: true }));
    expect(grid().getAttribute("aria-rowcount")).toBe("-1");
    expect(footer().getByText("Lignes chargées : 6")).toBeDefined();
  });

  it("total fourni : total + 1 ; « sur T »", () => {
    renderWithI18n(server({ hasMore: true, totalCount: 1284 }));
    expect(grid().getAttribute("aria-rowcount")).toBe("1285");
    expect(footer().getByText("Lignes chargées : 6 sur 1 284")).toBeDefined();
  });

  it("tout est chargé et aucun total : les lignes reçues sont le total", () => {
    renderWithI18n(server({ hasMore: false }));
    expect(grid().getAttribute("aria-rowcount")).toBe("7");
  });

  it("mode local : lignes affichées", () => {
    renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} />);
    expect(footer().getByText("Lignes affichées : 6")).toBeDefined();
  });
});

describe("états", () => {
  it("vide, vide après filtre, chargement", () => {
    const { rerender } = renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={[]} getRowId={getRowId} />);
    expect(screen.getByText(fr.dataTable.empty)).toBeDefined();
    expect(grid().getAttribute("aria-busy")).toBe("false");
    rerender(<DataTable label="Factures" columns={COLUMNS} rows={[]} getRowId={getRowId} loading />);
    expect(screen.getByText(fr.dataTable.loading)).toBeDefined();
    expect(grid().getAttribute("aria-busy")).toBe("true");
  });

  it("aucune ligne ne correspond au filtre", () => {
    renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} defaultFilters={[{ columnId: "customer", op: "eq", value: "zzz" }]} />);
    expect(screen.getByText(fr.dataTable.emptyFiltered)).toBeDefined();
  });
});

describe("rendu personnalisé (`cell`)", () => {
  it("la colonne avec `cell` est rendue ; un texte contenant du HTML reste du texte", () => {
    const columns: GridColumn<Invoice>[] = COLUMNS.map((column) =>
      column.id === "customer" ? { ...column, cell: ({ text, row }) => <mark title={row.number}>{text}</mark> } : column,
    );
    const rows = [{ ...pick(SMALL, 0), customer: "<b>gras</b>" }];
    const { container } = renderWithI18n(<DataTable label="Factures" columns={columns} rows={rows} getRowId={getRowId} />);
    const mark = container.querySelector("mark");
    expect(mark?.textContent).toBe("<b>gras</b>");
    expect(mark?.getAttribute("title")).toBe("F-001");
    expect(container.querySelector("b")).toBeNull();
  });
});

describe("langues", () => {
  it("français : textes, montants et dates par Intl", () => {
    renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} />);
    expect(screen.getAllByText(fr.dataTable.footer.displayed.replace("{{rows}}", "6")).length).toBeGreaterThan(0);
    expect(spaces(columnTexts(grid(), 4)[0] ?? "")).toBe("100,00 $US");
    expect(columnTexts(grid(), 3)[0]).toBe("10 mars 2026");
  });

  it("anglais : mêmes données, autres formats et textes", () => {
    renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} />, "en");
    expect(screen.getAllByText(en.dataTable.footer.displayed.replace("{{rows}}", "6")).length).toBeGreaterThan(0);
    expect(columnTexts(grid(), 4)[0]).toBe("$100.00");
    expect(columnTexts(grid(), 3)[0]).toBe("Mar 10, 2026");
  });

  it("valeur illisible : texte brut et libellé accessible, pas seulement une couleur", () => {
    const rows = [{ ...pick(SMALL, 0), total: "abc" }];
    renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={rows} getRowId={getRowId} />);
    expect(screen.getByText(fr.dataTable.invalidValue)).toBeDefined();
    expect(screen.getByText("abc")).toBeDefined();
  });
});
