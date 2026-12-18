// @vitest-environment jsdom
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import "../../dom-shims";
import { DataTable } from "@/components/data-table";
import { fr } from "@/i18n/locales/fr";

import { COLUMNS, makeInvoices, SMALL, type Invoice } from "./fixtures";
import { cellAt, focusCell, press, renderWithI18n, useGridEnvironment } from "./harness";

useGridEnvironment();
const getRowId = (row: Invoice) => row.id;

describe("clavier", () => {
  it("flèches, Début/Fin, Ctrl+Début/Fin : le focus suit, l'en-tête est la ligne -1", () => {
    const { container } = renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} />);
    focusCell(container, -1, 0);
    press("ArrowRight");
    expect(document.activeElement).toBe(cellAt(container, -1, 1));
    press("ArrowDown");
    expect(document.activeElement).toBe(cellAt(container, 0, 1));
    press("ArrowDown");
    expect(document.activeElement).toBe(cellAt(container, 1, 1));
    press("ArrowUp");
    press("ArrowUp");
    expect(document.activeElement).toBe(cellAt(container, -1, 1));
    press("ArrowUp");
    expect(document.activeElement).toBe(cellAt(container, -1, 1));
    press("End");
    expect(document.activeElement).toBe(cellAt(container, -1, 5));
    press("Home");
    expect(document.activeElement).toBe(cellAt(container, -1, 0));
    press("End", { ctrlKey: true });
    expect(document.activeElement).toBe(cellAt(container, 5, 5));
    press("Home", { ctrlKey: true });
    expect(document.activeElement).toBe(cellAt(container, -1, 0));
  });

  it("Page haut/bas : une page de lignes ; la cellule d'arrivée est montée et focalisée", () => {
    const { container } = renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={makeInvoices(100)} getRowId={getRowId} />);
    focusCell(container, 0, 0);
    press("PageDown");
    expect(document.activeElement).toBe(cellAt(container, 8, 0));
    press("PageDown");
    expect(document.activeElement).toBe(cellAt(container, 16, 0));
    press("PageUp");
    expect(document.activeElement).toBe(cellAt(container, 8, 0));
    press("End", { ctrlKey: true });
    expect(document.activeElement).toBe(cellAt(container, 99, 5));
    expect(screen.getByRole("grid", { name: "Factures" }).querySelectorAll('[tabindex="0"]')).toHaveLength(1);
  });

  it("Entrée sur un en-tête trie, le focus reste sur l'en-tête", () => {
    const { container } = renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} />);
    const header = focusCell(container, -1, 1);
    press("Enter");
    expect(header.getAttribute("aria-sort")).toBe("ascending");
    expect(document.activeElement).toBe(header);
  });

  it("un élément interne (bouton) qui a le focus n'est pas détourné par la grille", () => {
    const { container } = renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} />);
    focusCell(container, -1, 1);
    const button = screen.getByRole("button", { name: fr.dataTable.filter.open.replace("{{column}}", "Client") });
    fireEvent.keyDown(button, { key: "ArrowDown" });
    expect(document.activeElement).toBe(cellAt(container, -1, 1));
  });
});

describe("aide « ? »", () => {
  it("s'ouvre au clavier, piège le focus, Échap rend le focus à la cellule d'origine", async () => {
    const { container } = renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} />);
    const origin = focusCell(container, 0, 1);
    press("?");
    const dialog = await screen.findByRole("dialog", { name: fr.dataTable.help.heading });
    expect(dialog.contains(document.activeElement)).toBe(true);
    press("Tab");
    expect(dialog.contains(document.activeElement)).toBe(true);
    press("Escape");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(document.activeElement).toBe(origin);
  });

  it("le bouton d'aide ouvre la même boîte ; Échap rend le focus au bouton", async () => {
    renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} />);
    const button = screen.getByRole("button", { name: fr.dataTable.help.open });
    button.focus();
    fireEvent.click(button);
    await screen.findByRole("dialog", { name: fr.dataTable.help.heading });
    press("Escape");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(document.activeElement).toBe(button);
  });
});
