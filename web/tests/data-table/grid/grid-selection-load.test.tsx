// @vitest-environment jsdom
import { fireEvent, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import "../../dom-shims";
import { DataTable } from "@/components/data-table";
import { fr } from "@/i18n/locales/fr";

import { COLUMNS, makeInvoices, SERVER_COLUMNS, SERVER_FIELDS, SMALL, type Invoice } from "./fixtures";
import { focusCell, press, renderWithI18n, scrollGrid, settle, useGridEnvironment } from "./harness";

useGridEnvironment();
const getRowId = (row: Invoice) => row.id;
const grid = () => screen.getByRole("grid", { name: "Factures" });
const rowBox = (n: number) => screen.getByRole("checkbox", { name: fr.dataTable.selectRow.replace("{{row}}", String(n)) });
const allBox = () => screen.getByRole("checkbox", { name: fr.dataTable.selectAll });
const selectedCount = () => within(screen.getByRole("group", { name: fr.dataTable.footer.label })).queryByText(/Lignes sélectionnées/)?.textContent;
const selectedRows = () => within(grid()).getAllByRole("row").filter((row) => row.getAttribute("aria-selected") === "true").length;

describe("sélection de lignes", () => {
  it("une ligne : état exposé, aria-selected, compteur", () => {
    const onSelectionChange = vi.fn();
    renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} selectable onSelectionChange={onSelectionChange} />);
    expect(selectedCount()).toBe("Lignes sélectionnées : 0");
    fireEvent.click(rowBox(2));
    expect([...(onSelectionChange.mock.lastCall?.[0] as ReadonlySet<string>)]).toEqual(["inv-2"]);
    expect(selectedRows()).toBe(1);
    expect(selectedCount()).toBe("Lignes sélectionnées : 1");
    fireEvent.click(rowBox(2));
    expect(selectedRows()).toBe(0);
  });

  it("tout : toutes les lignes affichées, état partiel indiqué sur la case de l'en-tête", () => {
    renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} selectable />);
    fireEvent.click(rowBox(1));
    expect((allBox() as HTMLInputElement).indeterminate).toBe(true);
    fireEvent.click(allBox());
    expect(selectedRows()).toBe(6);
    expect((allBox() as HTMLInputElement).checked).toBe(true);
    expect((allBox() as HTMLInputElement).indeterminate).toBe(false);
    fireEvent.click(allBox());
    expect(selectedRows()).toBe(0);
  });

  it("Maj+clic : plage de lignes", () => {
    renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} selectable />);
    fireEvent.click(rowBox(2));
    fireEvent.click(rowBox(5), { shiftKey: true });
    expect(selectedRows()).toBe(4);
    expect((rowBox(1) as HTMLInputElement).checked).toBe(false);
    expect((rowBox(4) as HTMLInputElement).checked).toBe(true);
  });

  it("clavier : Espace bascule la ligne active, Maj+Espace étend la plage, Ctrl+A sélectionne tout", () => {
    const { container } = renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} selectable />);
    focusCell(container, 1, 0);
    press(" ");
    expect(selectedRows()).toBe(1);
    focusCell(container, 4, 0);
    press(" ", { shiftKey: true });
    expect(selectedRows()).toBe(4);
    press("a", { ctrlKey: true });
    expect(selectedRows()).toBe(6);
  });

  it("sélection contrôlée : l'appelant décide", () => {
    const onSelectionChange = vi.fn();
    const { rerender } = renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} selectable selection={new Set(["inv-3"])} onSelectionChange={onSelectionChange} />);
    expect(selectedRows()).toBe(1);
    fireEvent.click(rowBox(1));
    expect(selectedRows()).toBe(1);
    expect([...(onSelectionChange.mock.lastCall?.[0] as ReadonlySet<string>)].sort()).toEqual(["inv-1", "inv-3"]);
    rerender(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} selectable selection={new Set(["inv-1", "inv-3"])} onSelectionChange={onSelectionChange} />);
    expect(selectedRows()).toBe(2);
  });
});

describe("chargement à la demande", () => {
  const tree = (rows: readonly Invoice[], extra: { cursor?: string; loading?: boolean; hasMore?: boolean }, onLoadMore: () => void) => (
    <DataTable label="Factures" mode="server" serverFields={SERVER_FIELDS} columns={SERVER_COLUMNS} rows={rows} getRowId={getRowId} hasMore={extra.hasMore ?? true} loading={extra.loading ?? false} cursor={extra.cursor} onLoadMore={onLoadMore} />
  );

  it("une seule fois par curseur, jamais pendant un chargement, jamais sans suite", async () => {
    const onLoadMore = vi.fn();
    const first = makeInvoices(60);
    const { rerender } = renderWithI18n(tree(first, { cursor: "c1" }, onLoadMore));
    expect(onLoadMore).not.toHaveBeenCalled();
    scrollGrid(grid(), 60 * 32);
    await settle();
    expect(onLoadMore).toHaveBeenCalledTimes(1);
    scrollGrid(grid(), 0);
    scrollGrid(grid(), 60 * 32);
    await settle();
    rerender(tree(first, { cursor: "c1", loading: true }, onLoadMore));
    rerender(tree(first, { cursor: "c1" }, onLoadMore));
    await settle();
    expect(onLoadMore).toHaveBeenCalledTimes(1);

    rerender(tree(makeInvoices(120), { cursor: "c2", loading: true }, onLoadMore));
    scrollGrid(grid(), 120 * 32);
    await settle();
    expect(onLoadMore).toHaveBeenCalledTimes(1);
    rerender(tree(makeInvoices(120), { cursor: "c2" }, onLoadMore));
    await settle();
    expect(onLoadMore).toHaveBeenCalledTimes(2);

    rerender(tree(makeInvoices(120), { cursor: "c3", hasMore: false }, onLoadMore));
    scrollGrid(grid(), 0);
    scrollGrid(grid(), 120 * 32);
    await settle();
    expect(onLoadMore).toHaveBeenCalledTimes(2);
  });

  it("liste courte avec une suite : la fenêtre n'est pas remplie, on charge une fois", async () => {
    const onLoadMore = vi.fn();
    const rows = makeInvoices(5);
    const { rerender } = renderWithI18n(tree(rows, { cursor: "c1" }, onLoadMore));
    await settle();
    expect(onLoadMore).toHaveBeenCalledTimes(1);
    rerender(tree(rows, { cursor: "c1" }, onLoadMore));
    await settle();
    expect(onLoadMore).toHaveBeenCalledTimes(1);
  });

  it("jamais pendant `loading`", async () => {
    const onLoadMore = vi.fn();
    renderWithI18n(tree(makeInvoices(5), { cursor: "c1", loading: true }, onLoadMore));
    await settle();
    expect(onLoadMore).not.toHaveBeenCalled();
  });

  it("le bouton « Charger plus » : relance possible, désactivé pendant un chargement ; absent en local", async () => {
    const onLoadMore = vi.fn();
    const rows = makeInvoices(5);
    const { rerender } = renderWithI18n(tree(rows, { cursor: "c1" }, onLoadMore));
    await settle();
    expect(onLoadMore).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: fr.dataTable.loadMore }));
    expect(onLoadMore).toHaveBeenCalledTimes(2);
    rerender(tree(rows, { cursor: "c1", loading: true }, onLoadMore));
    expect(screen.getByRole<HTMLButtonElement>("button", { name: fr.dataTable.loadMore }).disabled).toBe(true);
    rerender(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} />);
    expect(screen.queryByRole("button", { name: fr.dataTable.loadMore })).toBeNull();
  });
});
