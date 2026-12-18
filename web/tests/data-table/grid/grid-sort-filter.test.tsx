// @vitest-environment jsdom
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import "../../dom-shims";
import { DataTable } from "@/components/data-table";
import type { QueryChange } from "@/components/data-table/grid/types";
import { formatMoney } from "@/lib/format";
import { fr } from "@/i18n/locales/fr";

import { COLUMNS, pick, SERVER_COLUMNS, SERVER_FIELDS, SMALL, type Invoice } from "./fixtures";
import { cellAt, columnTexts, focusCell, press, renderWithI18n, spaces, useGridEnvironment } from "./harness";

useGridEnvironment();
const getRowId = (row: Invoice) => row.id;
const grid = () => screen.getByRole("grid", { name: "Factures", hidden: true });
const header = (container: HTMLElement, column: number) => cellAt(container, -1, column);
const names = () => columnTexts(grid(), 1);
const server = (rows: readonly Invoice[], onQueryChange?: (change: QueryChange) => void) => (
  <DataTable label="Factures" mode="server" serverFields={SERVER_FIELDS} columns={SERVER_COLUMNS} rows={rows} getRowId={getRowId} onQueryChange={onQueryChange} />
);
const local = () => <DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} />;

describe("tri local", () => {
  it("clic : croissant, décroissant, retiré ; aria-sort suit", () => {
    const { container } = renderWithI18n(local());
    const customer = header(container, 1);
    expect(customer.getAttribute("aria-sort")).toBe("none");
    fireEvent.click(customer);
    expect(customer.getAttribute("aria-sort")).toBe("ascending");
    expect(names()).toEqual(["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot"]);
    fireEvent.click(customer);
    expect(customer.getAttribute("aria-sort")).toBe("descending");
    expect(names()[0]).toBe("Foxtrot");
    fireEvent.click(customer);
    expect(customer.getAttribute("aria-sort")).toBe("none");
    expect(names()).toEqual(["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot"]);
  });

  it("Maj+clic : tri multiple (statut puis client décroissant)", () => {
    const { container } = renderWithI18n(local());
    fireEvent.click(header(container, 2));
    fireEvent.click(header(container, 1), { shiftKey: true });
    fireEvent.click(header(container, 1), { shiftKey: true });
    expect(header(container, 2).getAttribute("aria-sort")).toBe("ascending");
    expect(header(container, 1).getAttribute("aria-sort")).toBe("descending");
    expect(names()).toEqual(["Charlie", "Foxtrot", "Delta", "Alpha", "Echo", "Bravo"]);
  });

  it("colonne non triable : pas d'aria-sort, le clic ne fait rien", () => {
    const { container } = renderWithI18n(local());
    const balance = header(container, 5);
    expect(balance.hasAttribute("aria-sort")).toBe(false);
    fireEvent.click(balance);
    expect(names()[0]).toBe("Alpha");
  });
});

describe("tri en mode serveur", () => {
  it("émet la requête du noyau et ne réordonne jamais les lignes reçues", () => {
    const received = [...SMALL].reverse();
    const onQueryChange = vi.fn();
    const { container } = renderWithI18n(server(received, onQueryChange));
    const before = columnTexts(grid(), 0);
    fireEvent.click(header(container, 2));
    expect(onQueryChange).toHaveBeenLastCalledWith({ sort: [{ columnId: "invoice_date", direction: "asc" }], filters: [], params: [["sort", "invoice_date"]] });
    fireEvent.click(header(container, 2));
    expect(onQueryChange).toHaveBeenLastCalledWith(expect.objectContaining({ params: [["sort", "-invoice_date"]] }));
    fireEvent.click(header(container, 3), { shiftKey: true });
    expect(onQueryChange).toHaveBeenLastCalledWith(expect.objectContaining({ params: [["sort", "-invoice_date,due_date"]] }));
    expect(columnTexts(grid(), 0)).toEqual(before);
  });

  it("colonnes que le serveur ne trie pas : aucun aria-sort, aucun appel", () => {
    const onQueryChange = vi.fn();
    const { container } = renderWithI18n(server(SMALL, onQueryChange));
    for (const column of [0, 1, 4]) {
      expect(header(container, column).hasAttribute("aria-sort")).toBe(false);
      fireEvent.click(header(container, column));
    }
    expect(onQueryChange).not.toHaveBeenCalled();
  });
});

async function openFilter(container: HTMLElement, column: number): Promise<HTMLElement> {
  focusCell(container, -1, column);
  press("ArrowDown", { altKey: true });
  return screen.findByRole("dialog");
}
const apply = () => {
  fireEvent.click(screen.getByRole("button", { name: fr.dataTable.filter.apply }));
};

describe("filtres locaux", () => {
  it("texte : s'ouvre au clavier, filtre, chip effaçable, entonnoir signalé par un libellé", async () => {
    const { container } = renderWithI18n(local());
    const dialog = await openFilter(container, 1);
    expect(within(dialog).getByText(fr.dataTable.filter.heading.replace("{{column}}", "Client"))).toBeDefined();
    fireEvent.change(within(dialog).getByLabelText(fr.dataTable.filter.value), { target: { value: "ech" } });
    apply();
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(names()).toEqual(["Echo"]);
    expect(screen.getByRole("button", { name: fr.dataTable.filter.active.replace("{{column}}", "Client") })).toBeDefined();
    const chip = screen.getByRole("button", { name: /Effacer le filtre/ });
    expect(chip.textContent).toContain("Client");
    expect(chip.textContent).toContain("ech");
    fireEvent.click(chip);
    expect(names()).toHaveLength(6);
    expect(screen.queryByRole("button", { name: /Filtre actif/ })).toBeNull();
  });

  it("Échap ferme le panneau et rend le focus à l'en-tête", async () => {
    const { container } = renderWithI18n(local());
    const origin = focusCell(container, -1, 1);
    await openFilter(container, 1);
    press("Escape");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(document.activeElement).toBe(origin);
    expect(names()).toHaveLength(6);
  });

  it("montant : supérieur à 100 (valeurs décimales exactes, devises ignorées par le filtre)", async () => {
    const { container } = renderWithI18n(local());
    const dialog = await openFilter(container, 4);
    fireEvent.change(within(dialog).getByLabelText(fr.dataTable.filter.operator), { target: { value: "gt" } });
    fireEvent.change(within(dialog).getByLabelText(fr.dataTable.filter.value), { target: { value: "100" } });
    apply();
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(names()).toEqual(["Bravo", "Charlie", "Delta", "Echo"]);
  });

  it("montant illisible : le panneau reste ouvert et explique pourquoi", async () => {
    const { container } = renderWithI18n(local());
    const dialog = await openFilter(container, 4);
    fireEvent.change(within(dialog).getByLabelText(fr.dataTable.filter.value), { target: { value: "abc" } });
    apply();
    expect(within(dialog).getByRole("alert").textContent).toBe(fr.dataTable.errors.invalid_decimal);
    expect(names()).toHaveLength(6);
  });

  it("date : comprise entre deux jours", async () => {
    const { container } = renderWithI18n(local());
    const dialog = await openFilter(container, 3);
    fireEvent.change(within(dialog).getByLabelText(fr.dataTable.filter.operator), { target: { value: "between" } });
    fireEvent.change(within(dialog).getByLabelText(fr.dataTable.filter.from), { target: { value: "2026-02-01" } });
    fireEvent.change(within(dialog).getByLabelText(fr.dataTable.filter.to), { target: { value: "2026-02-28" } });
    apply();
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(names()).toEqual(["Charlie", "Echo"]);
  });

  it("liste : est parmi plusieurs valeurs", async () => {
    const { container } = renderWithI18n(local());
    const dialog = await openFilter(container, 2);
    fireEvent.change(within(dialog).getByLabelText(fr.dataTable.filter.operator), { target: { value: "in" } });
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "Payée" }));
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "Brouillon" }));
    apply();
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(names()).toEqual(["Bravo", "Charlie", "Echo"]);
  });
});

describe("filtres en mode serveur", () => {
  it("émis tels quels par le noyau, jamais appliqués localement", async () => {
    const onQueryChange = vi.fn();
    const { container } = renderWithI18n(server(SMALL, onQueryChange));
    const dialog = await openFilter(container, 2);
    const operators = within(within(dialog).getByLabelText(fr.dataTable.filter.operator)).getAllByRole("option").map((option) => option.textContent);
    expect([...operators].sort()).toEqual([fr.dataTable.ops.eq, fr.dataTable.ops.gt, fr.dataTable.ops.gte, fr.dataTable.ops.lt, fr.dataTable.ops.lte].sort());
    expect(operators).not.toContain(fr.dataTable.ops.between);
    expect(operators).not.toContain(fr.dataTable.ops.empty);
    fireEvent.change(within(dialog).getByLabelText(fr.dataTable.filter.operator), { target: { value: "gte" } });
    fireEvent.change(within(dialog).getByLabelText(fr.dataTable.filter.value), { target: { value: "2026-02-01" } });
    apply();
    await waitFor(() => {
      expect(onQueryChange).toHaveBeenCalledTimes(1);
    });
    expect(onQueryChange).toHaveBeenCalledWith({
      sort: [],
      filters: [{ columnId: "invoice_date", op: "gte", value: "2026-02-01" }],
      params: [["filter[invoice_date][gte]", "2026-02-01"]],
    });
    expect(columnTexts(grid(), 0)).toHaveLength(6);
  });

  it("colonne que le serveur ne filtre pas (total) : ni entonnoir ni panneau", () => {
    const { container } = renderWithI18n(server(SMALL));
    expect(within(header(container, 4)).queryByRole("button")).toBeNull();
    focusCell(container, -1, 4);
    press("ArrowDown", { altKey: true });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("texte : opérateurs limités à ceux du serveur", async () => {
    const { container } = renderWithI18n(server(SMALL));
    const dialog = await openFilter(container, 0);
    const options = within(within(dialog).getByLabelText(fr.dataTable.filter.operator)).getAllByRole("option").map((option) => option.textContent);
    expect([...options].sort()).toEqual([fr.dataTable.ops.contains, fr.dataTable.ops.eq, fr.dataTable.ops.startswith].sort());
  });
});

describe("totaux", () => {
  const footer = () => screen.getByRole("group", { name: fr.dataTable.footer.label });

  it("par devise, sans jamais mélanger USD et CDF, et mis à jour après un filtre local", () => {
    renderWithI18n(local());
    const text = spaces(footer().textContent);
    expect(text).toContain("Total (USD) : 1 560,75 $US");
    expect(text).toContain(`Total (CDF) : ${spaces(formatMoney("105000", "CDF", "fr"))}`);
    expect(text).toContain("Solde (USD) : 710,00 $US");
    expect(text).not.toContain("106 560,75");
    expect(text).not.toContain(fr.dataTable.totals.loadedOnly);
  });

  it("filtre local : les totaux ne couvrent que les lignes affichées", () => {
    renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={SMALL} getRowId={getRowId} defaultFilters={[{ columnId: "status", op: "eq", value: "paid" }]} />);
    const text = spaces(footer().textContent);
    expect(text).toContain("Total (USD) : 250,50 $US");
    expect(text).not.toContain("1 560,75");
  });

  it("serveur avec suite : mention « lignes chargées » ; sans suite : plus de mention", () => {
    const { rerender } = renderWithI18n(<DataTable label="Factures" mode="server" serverFields={SERVER_FIELDS} columns={SERVER_COLUMNS} rows={SMALL} getRowId={getRowId} hasMore />);
    expect(footer().textContent).toContain(fr.dataTable.totals.loadedOnly);
    rerender(<DataTable label="Factures" mode="server" serverFields={SERVER_FIELDS} columns={SERVER_COLUMNS} rows={SMALL} getRowId={getRowId} hasMore={false} />);
    expect(footer().textContent).not.toContain(fr.dataTable.totals.loadedOnly);
  });

  it("valeurs illisibles : signalées, exclues de la somme", () => {
    renderWithI18n(<DataTable label="Factures" columns={COLUMNS} rows={[pick(SMALL, 0), { ...pick(SMALL, 1), total: "abc" }]} getRowId={getRowId} />);
    expect(footer().textContent).toContain(fr.dataTable.totals.invalid.replace("{{invalid}}", "1"));
    expect(spaces(footer().textContent)).toContain("Total (USD) : 100,00 $US");
  });
});
