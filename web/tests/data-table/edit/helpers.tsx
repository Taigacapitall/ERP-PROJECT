import { act, fireEvent, screen } from "@testing-library/react";
import { vi } from "vitest";

import "../../dom-shims";
import { DataTable } from "@/components/data-table";
import type { CommitHandler } from "@/components/data-table/edit/types";
import type { DataTableProps } from "@/components/data-table/grid/types";
import type { Language } from "@/i18n";

import { cellAt, focusCell, renderWithI18n } from "../grid/harness";

import { COLUMNS, CUSTOMERS, fakeCommit, getRowId, getRowVersion, type Customer } from "./fixtures";

export { cellAt, focusCell };

/** Exécute `action` dans `act` et laisse les promesses (envoi, réponse) se résoudre. */
export async function flush(action: () => void): Promise<void> {
  await act(async () => {
    action();
    await Promise.resolve();
  });
}

export interface Setup {
  readonly container: HTMLElement;
  readonly handler: CommitHandler;
  readonly calls: ReturnType<typeof fakeCommit>["calls"];
  readonly grid: HTMLElement;
}

export function setup(props: Partial<DataTableProps<Customer>> = {}, language: Language = "fr", commit = fakeCommit()): Setup {
  const { container } = renderWithI18n(
    <DataTable
      label="Clients"
      columns={COLUMNS}
      rows={CUSTOMERS}
      getRowId={getRowId}
      getRowVersion={getRowVersion}
      onCommit={commit.handler}
      {...props}
    />,
    language,
  );
  return { container, handler: commit.handler, calls: commit.calls, grid: screen.getByRole("grid", { name: "Clients" }) };
}

/** Touche sur l'élément qui a le focus ; asynchrone : laisse l'envoi se résoudre. */
export async function key(name: string, init: KeyboardEventInit = {}, target: Element | null = document.activeElement): Promise<void> {
  if (target === null) throw new Error("aucun élément n'a le focus");
  await flush(() => {
    fireEvent.keyDown(target, { key: name, ...init });
  });
}

export function editor(container: HTMLElement): HTMLInputElement | HTMLSelectElement | null {
  return container.querySelector<HTMLInputElement | HTMLSelectElement>('[role="gridcell"] input:not([type="checkbox"]), [role="gridcell"] select');
}

export function mustEditor(container: HTMLElement): HTMLInputElement {
  const found = editor(container);
  if (!(found instanceof HTMLInputElement)) throw new Error("éditeur texte absent");
  return found;
}

export async function typeInto(input: HTMLInputElement, value: string): Promise<void> {
  await flush(() => {
    fireEvent.change(input, { target: { value } });
  });
}

export function notice(container: HTMLElement): string {
  return Array.from(container.querySelectorAll("[data-edit-notice]")).map((node) => node.textContent).join("");
}

export interface FakeClipboard {
  readonly setData: ReturnType<typeof vi.fn>;
  readonly getData: ReturnType<typeof vi.fn>;
  readonly asked: string[];
}

export function clipboard(contents: Record<string, string> = {}): FakeClipboard {
  const asked: string[] = [];
  return {
    asked,
    setData: vi.fn(),
    getData: vi.fn((type: string) => {
      asked.push(type);
      return contents[type] ?? "";
    }),
  };
}

export async function paste(text: string, html?: string, target: Element | null = document.activeElement): Promise<FakeClipboard> {
  if (target === null) throw new Error("aucun élément n'a le focus");
  const data = clipboard({ "text/plain": text, ...(html === undefined ? {} : { "text/html": html }) });
  await flush(() => {
    fireEvent.paste(target, { clipboardData: data });
  });
  return data;
}

export function copy(target: Element | null = document.activeElement): FakeClipboard {
  if (target === null) throw new Error("aucun élément n'a le focus");
  const data = clipboard();
  fireEvent.copy(target, { clipboardData: data });
  return data;
}

export function selectedCells(container: HTMLElement): string[] {
  return Array.from(container.querySelectorAll<HTMLElement>('[role="gridcell"][aria-selected="true"]')).map((cell) => cell.dataset.cell ?? "");
}
