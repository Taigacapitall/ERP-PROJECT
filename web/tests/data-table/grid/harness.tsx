import { act, cleanup, fireEvent, render, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { I18nextProvider } from "react-i18next";
import { afterEach, beforeEach, expect, vi } from "vitest";

import { createI18n, type Language } from "@/i18n";

import { installBench, type Bench, type BenchOptions } from "./bench";

export const spaces = (text: string) => text.replace(/[\u202f\u00a0]/g, " ");

/** Banc d'essai + espion console : un avertissement React ou Radix fait échouer le test. */
export function useGridEnvironment(options: BenchOptions = {}) {
  let bench: Bench | null = null;
  const calls: unknown[][] = [];
  beforeEach(() => {
    calls.length = 0;
    bench = installBench(options);
    vi.spyOn(console, "error").mockImplementation((...args: unknown[]) => {
      calls.push(args);
    });
    vi.spyOn(console, "warn").mockImplementation((...args: unknown[]) => {
      calls.push(args);
    });
  });
  afterEach(() => {
    cleanup();
    bench?.restore();
    bench = null;
    expect(calls, "aucun avertissement React ni Radix").toEqual([]);
  });
  return {
    get bench(): Bench {
      if (bench === null) throw new Error("banc non installé");
      return bench;
    },
  };
}

export function renderWithI18n(ui: ReactElement, language: Language = "fr") {
  const i18n = createI18n(language);
  const wrap = (node: ReactElement) => <I18nextProvider i18n={i18n}>{node}</I18nextProvider>;
  const result = render(wrap(ui));
  return { ...result, rerender: (next: ReactElement) => {
      result.rerender(wrap(next));
    },
  };
}

export function cellAt(container: HTMLElement, row: number, column: number): HTMLElement {
  const found = container.querySelector<HTMLElement>(`[data-cell="${String(row)}:${String(column)}"]`);
  if (found === null) throw new Error(`cellule ${String(row)}:${String(column)} non montée`);
  return found;
}

export function focusCell(container: HTMLElement, row: number, column: number): HTMLElement {
  const cell = cellAt(container, row, column);
  act(() => {
    cell.focus();
  });
  return cell;
}

export function press(key: string, init: KeyboardEventInit = {}): void {
  const target = document.activeElement;
  if (target === null) throw new Error("aucun élément n'a le focus");
  fireEvent.keyDown(target, { key, ...init });
}

export function bodyRows(grid: HTMLElement): HTMLElement[] {
  return within(grid).getAllByRole("row").slice(1);
}

/** Textes d'une colonne de données (index public), dans l'ordre du DOM. */
export function columnTexts(grid: HTMLElement, column: number): string[] {
  return Array.from(
    grid.querySelectorAll<HTMLElement>(`[role="gridcell"][data-cell$=":${String(column)}"]`),
  ).map((cell) => cell.textContent);
}

/** Laisse le virtualiseur terminer son défilement (il réarme `isScrolling` après un délai). */
export async function settle(): Promise<void> {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 200));
  });
}

export function scrollGrid(grid: HTMLElement, top: number): void {
  act(() => {
    grid.scrollTop = top;
  });
}
