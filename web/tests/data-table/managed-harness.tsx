// Banc d'essai d'E7d : `ManagedDataTable` avec un stockage en mémoire, sans réseau, sans écran d'E4.
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect } from "vitest";

import "../dom-shims";
import { ManagedDataTable, type ManagedDataTableProps } from "@/components/data-table";
import type { ManagedColumn } from "@/components/data-table/columns/types";
import { createLocalViewStore, type StorageLike } from "@/components/data-table/views/local-store";
import type { Retention } from "@/components/data-table/views/types";
import type { Language } from "@/i18n";

import { COLUMNS, CUSTOMERS, getRowId, type Customer } from "./edit/fixtures";
import { renderWithI18n } from "./grid/harness";

export function memoryArea(): StorageLike & { readonly data: Map<string, string> } {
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
  };
}

export function makeStore(retention?: Retention) {
  const local = memoryArea();
  const session = memoryArea();
  const store = createLocalViewStore({ persistent: () => local, session: () => session, ...(retention === undefined ? {} : { retention }) });
  return { store, local, session };
}

/** `code` n'est pas masquable (identifiant de ligne). Tableau STABLE, comme l'exige l'API. */
export const MANAGED: readonly ManagedColumn<Customer>[] = COLUMNS.map((column) => (column.id === "code" ? { ...column, hideable: false } : column));

export const ACME = { entreprise: "acme", utilisateur: "u1" } as const;

export async function settle(): Promise<void> {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

type Props = Partial<ManagedDataTableProps<Customer>>;

export async function mount(props: Props = {}, language: Language = "fr") {
  const base: ManagedDataTableProps<Customer> = { label: "Clients", columns: MANAGED, rows: CUSTOMERS, getRowId, tableId: "customers", scope: ACME, store: makeStore().store, ...props };
  const rendered = renderWithI18n(<ManagedDataTable {...base} />, language);
  await settle();
  return { ...rendered, update: async (next: Props) => {
      rendered.rerender(<ManagedDataTable {...base} {...next} />);
      await settle();
    } };
}

// `hidden: true` : un menu Radix ouvert masque le reste de la page aux technologies d'assistance (aria-hidden).
export const grid = () => screen.getByRole("grid", { name: "Clients", hidden: true });
export const headers = () => within(grid()).getAllByRole("columnheader", { hidden: true }).map((cell) => cell.textContent);
export const rowCount = () => within(grid()).getAllByRole("row", { hidden: true }).length;

/** Ouvre un menu Radix au clavier (jsdom ne simule pas le pointeur d'un navigateur). */
export async function openMenu(name: string): Promise<HTMLElement> {
  const trigger = screen.getByRole("button", { name, hidden: true });
  fireEvent.keyDown(trigger, { key: "Enter" });
  return screen.findByRole("menu");
}

/** Ferme le menu ouvert (Échap) et attend qu'il ait disparu : le reste de la page redevient accessible. */
export async function closeMenu(menu: HTMLElement): Promise<void> {
  fireEvent.keyDown(menu, { key: "Escape" });
  await waitFor(() => {
    expect(document.querySelector('[role="menu"]')).toBeNull();
  });
}

/** `nth` : 0 = groupe « Afficher », 1 = groupe « Figer à gauche » (le même nom y figure deux fois). */
export async function toggleItem(menu: HTMLElement, name: string | RegExp, nth = 0): Promise<void> {
  const item = within(menu).getAllByRole("menuitemcheckbox", { name })[nth];
  if (item === undefined) throw new Error("entrée de menu absente");
  fireEvent.click(item);
  await settle();
}

export const status = () => Array.from(document.querySelectorAll('[role="status"]')).map((node) => node.textContent).join(" | ");
