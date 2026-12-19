// @vitest-environment jsdom
import { act, fireEvent, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { fr } from "@/i18n/locales/fr";

import { useGridEnvironment } from "../grid/harness";

import { COLUMNS, CUSTOMERS, fakeCommit, ok, type Customer } from "./fixtures";
import { cellAt, copy, editor, focusCell, key, notice, paste, selectedCells, setup, flush } from "./helpers";

useGridEnvironment();

/** Sélectionne la plage (r, c) → (r+dr, c+dc) au clavier, comme un utilisateur. */
async function select(container: HTMLElement, row: number, column: number, dr: number, dc: number) {
  focusCell(container, row, column);
  for (let i = 0; i < dc; i += 1) await key("ArrowRight", { shiftKey: true });
  for (let i = 0; i < dr; i += 1) await key("ArrowDown", { shiftKey: true });
}

describe("6. sélection de plage", () => {
  it("Maj+flèches étend la plage ; la cellule active reste l'ancre ; aria-selected sur chaque cellule", async () => {
    const { container } = setup();
    const anchor = focusCell(container, 1, 1);
    await key("ArrowRight", { shiftKey: true });
    await key("ArrowRight", { shiftKey: true });
    await key("ArrowDown", { shiftKey: true });
    expect(selectedCells(container).sort()).toEqual(["1:1", "1:2", "1:3", "2:1", "2:2", "2:3"]);
    expect(document.activeElement).toBe(anchor);
    expect(cellAt(container, 0, 1).getAttribute("aria-selected")).toBe("false");
    expect(cellAt(container, 1, 3).getAttribute("aria-selected")).toBe("true");
    await key("ArrowLeft", { shiftKey: true });
    expect(selectedCells(container)).not.toContain("1:3");
  });

  it("une flèche seule efface la plage", async () => {
    const { container } = setup();
    focusCell(container, 1, 1);
    await key("ArrowRight", { shiftKey: true });
    expect(selectedCells(container)).toHaveLength(2);
    await key("ArrowDown");
    expect(selectedCells(container)).toEqual([]);
  });

  it("Échap efface la plage", async () => {
    const { container } = setup();
    focusCell(container, 1, 1);
    await key("ArrowDown", { shiftKey: true });
    await key("Escape");
    expect(selectedCells(container)).toEqual([]);
  });

  it("Ctrl+A sélectionne toutes les cellules de données et l'annonce", async () => {
    const { container } = setup();
    focusCell(container, 2, 2);
    await key("a", { ctrlKey: true });
    expect(selectedCells(container)).toHaveLength(CUSTOMERS.length * COLUMNS.length);
    expect(notice(container)).toBe(`Cellules sélectionnées : ${String(CUSTOMERS.length * COLUMNS.length)}.`);
  });

  it("Maj+clic étend depuis la cellule active", async () => {
    const { container } = setup();
    focusCell(container, 0, 1);
    await flush(() => {
      fireEvent.mouseDown(cellAt(container, 2, 3), { shiftKey: true, button: 0 });
    });
    expect(selectedCells(container).sort()).toEqual(["0:1", "0:2", "0:3", "1:1", "1:2", "1:3", "2:1", "2:2", "2:3"]);
    expect(document.activeElement).toBe(cellAt(container, 0, 1));
  });

  it("clic-glisser : la plage suit la souris, puis s'arrête au relâchement", async () => {
    const { container } = setup();
    const start = cellAt(container, 0, 1);
    await flush(() => {
      fireEvent.mouseDown(start, { button: 0 });
      start.focus();
    });
    await flush(() => {
      fireEvent.mouseOver(cellAt(container, 1, 2), { buttons: 1 });
    });
    expect(selectedCells(container).sort()).toEqual(["0:1", "0:2", "1:1", "1:2"]);
    await flush(() => {
      fireEvent.mouseUp(document);
    });
    await flush(() => {
      fireEvent.mouseOver(cellAt(container, 3, 4), { buttons: 1 });
    });
    expect(selectedCells(container)).toHaveLength(4);
  });

  it("cohabite avec la sélection de lignes : Ctrl+A sur une cellule = plage ; sur l'en-tête = lignes", async () => {
    const { container } = setup({ selectable: true });
    focusCell(container, 0, 1);
    await key("a", { ctrlKey: true });
    expect(selectedCells(container)).toHaveLength(CUSTOMERS.length * COLUMNS.length);
    expect(container.querySelectorAll('[role="row"][aria-selected="true"]')).toHaveLength(0);
    focusCell(container, -1, 1);
    await key("a", { ctrlKey: true });
    expect(container.querySelectorAll('[role="row"][aria-selected="true"]')).toHaveLength(CUSTOMERS.length);
    focusCell(container, 1, 1);
    await key(" ");
    expect(container.querySelectorAll('[role="row"][aria-selected="true"]')).toHaveLength(CUSTOMERS.length - 1);
    expect(editor(container)).toBeNull(); // Espace coche la ligne, il n'ouvre pas l'éditeur
  });

  it("sans onCommit ni cellSelection : Ctrl+A garde le comportement d'E7b (lignes)", async () => {
    const { container } = setup({ onCommit: undefined, selectable: true });
    focusCell(container, 0, 1);
    await key("a", { ctrlKey: true });
    expect(container.querySelectorAll('[role="row"][aria-selected="true"]')).toHaveLength(CUSTOMERS.length);
    expect(selectedCells(container)).toEqual([]);
  });
});

describe("7. copie", () => {
  it("plage : TSV exact en text/plain seulement", async () => {
    const { container } = setup();
    focusCell(container, 0, 1);
    await key("ArrowRight", { shiftKey: true });
    await key("ArrowDown", { shiftKey: true });
    const data = copy();
    expect(data.setData).toHaveBeenCalledTimes(1);
    expect(data.setData).toHaveBeenCalledWith("text/plain", "Société Kasaï Négo\tLubumbashi\r\nÉtoile du Sud\t\r\n");
    expect(notice(container)).toBe("Cellules copiées : 4.");
  });

  it.each([
    ["fr", "1240,00"],
    ["en", "1240.00"],
  ] as const)("cellule seule, montant selon la langue (%s)", (language, expected) => {
    const { container } = setup({}, language);
    focusCell(container, 0, 4);
    expect(copy().setData).toHaveBeenCalledWith("text/plain", `${expected}\r\n`);
  });

  it("séparateur décimal passé au composant", () => {
    const { container } = setup({ decimalSeparator: "." });
    focusCell(container, 0, 4);
    expect(copy().setData).toHaveBeenCalledWith("text/plain", "1240.00\r\n");
  });

  it("formule neutralisée", () => {
    const rows: readonly Customer[] = [{ ...(CUSTOMERS[0] as Customer), name: "=1+1" }];
    const { container } = setup({ rows });
    focusCell(container, 0, 1);
    expect(copy().setData).toHaveBeenCalledWith("text/plain", "'=1+1\r\n");
  });

  it("dans l'éditeur, la copie reste native", async () => {
    const { container } = setup();
    focusCell(container, 0, 1);
    await key("F2");
    const data = copy();
    expect(data.setData).not.toHaveBeenCalled();
    expect(editor(container)).not.toBeNull();
  });
});

describe("8. collage", () => {
  it("plan exact : regroupé par ligne, un seul appel, résultat annoncé", async () => {
    const { container, calls } = setup();
    focusCell(container, 0, 1);
    const data = await paste("Alpha\tNairobi\nBeta\tKolwezi");
    expect(data.asked).toEqual(["text/plain"]);
    expect(calls).toHaveLength(1);
    expect(calls[0]?.changes).toEqual([
      { rowId: "c-1", version: "v1", values: { name: "Alpha", city: "Nairobi" } },
      { rowId: "c-2", version: "v2", values: { name: "Beta", city: "Kolwezi" } },
    ]);
    expect(notice(container)).toContain("Lignes modifiées : 2. Lignes refusées ou non confirmées : 0.");
    expect(cellAt(container, 0, 1).textContent).toBe("Société Kasaï Négo"); // l'écran n'a pas renvoyé les lignes
  });

  it("collage sur une plage : l'ancre est le coin haut-gauche", async () => {
    const { container, calls } = setup();
    focusCell(container, 2, 3);
    await key("ArrowLeft", { shiftKey: true });
    await key("ArrowUp", { shiftKey: true });
    await paste("Z");
    expect(calls[0]?.changes).toEqual([{ rowId: "c-2", version: "v2", values: { city: "Z" } }]);
  });

  it("une cellule invalide : RIEN n'est écrit, la liste donne ligne, colonne et code", async () => {
    const { container, calls } = setup();
    focusCell(container, 0, 1);
    await paste("Alpha\tNairobi\tactive\tabc\nBeta\t\tinactive\t5");
    expect(calls).toHaveLength(0);
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("Collage refusé : rien n’a été écrit. Cellules refusées : 1.");
    expect(alert.textContent).toContain(`Ligne 1, Plafond : ${fr.dataTable.errors.invalid_decimal}`);
  });

  it("hors de la liste, colonne non modifiable, devise étrangère", async () => {
    const { container, calls } = setup();
    focusCell(container, 4, 1);
    await paste("a\nb");
    expect(screen.getByRole("alert").textContent).toContain(fr.dataTable.errors.paste_out_of_range);
    focusCell(container, 0, 0);
    await paste("X");
    expect(screen.getByRole("alert").textContent).toContain(fr.dataTable.errors.read_only_cell);
    focusCell(container, 0, 4);
    await paste("100 EUR");
    expect(screen.getByRole("alert").textContent).toContain(fr.dataTable.errors.currency_mismatch);
    expect(calls).toHaveLength(0);
  });

  it("text/html est ignoré : un <img onerror> collé reste du texte et n'est jamais lu", async () => {
    const { container, calls } = setup();
    focusCell(container, 0, 1);
    const hostile = "<img src=x onerror=alert(1)>";
    const data = await paste(hostile, `<b>${hostile}</b>`);
    expect(data.asked).not.toContain("text/html");
    expect(container.querySelector("img")).toBeNull();
    expect(calls[0]?.changes[0]?.values).toEqual({ name: hostile });
    expect(container.innerHTML).not.toContain("<img");
  });

  it("plafond d'E7a : un collage trop gros est refusé en bloc", async () => {
    const { container, calls } = setup();
    focusCell(container, 0, 1);
    await paste("a".repeat(5 * 1024 * 1024 + 1));
    expect(calls).toHaveLength(0);
    expect(screen.getByRole("alert").textContent).toContain(fr.dataTable.errors.paste_too_large);
  });

  it("rien à modifier : annoncé, aucun appel", async () => {
    const { container, calls } = setup();
    focusCell(container, 0, 1);
    await paste("Société Kasaï Négo");
    expect(calls).toHaveLength(0);
    expect(notice(container)).toBe(fr.dataTable.edit.notice.nothing_to_change);
  });

  it("hors ligne : refusé", async () => {
    const { container, calls } = setup({ editingDisabled: true });
    focusCell(container, 0, 1);
    await paste("A");
    expect(calls).toHaveLength(0);
    expect(notice(container)).toBe(fr.dataTable.edit.notice.editing_disabled);
  });

  it("dans l'éditeur, le collage reste natif", async () => {
    const { container, calls } = setup();
    focusCell(container, 0, 1);
    await key("F2");
    await paste("A", undefined, editor(container));
    expect(calls).toHaveLength(0);
    expect(editor(container)).not.toBeNull();
  });

  const BIG = "N1\tV1\tactive\t1\t01/01/2026\nN2\tV2\tinactive\t2\t02/01/2026\nN3\tV3\tactive\t3\t03/01/2026\nN4\tV4\tinactive\t4\t04/01/2026\nN5\tV5\tactive\t5\t05/01/2026";

  it("au-delà de 20 cellules à modifier : confirmation ; annuler n'envoie rien", async () => {
    const { container, calls } = setup();
    focusCell(container, 0, 1);
    await paste(BIG);
    const dialog = screen.getByRole("dialog");
    expect(dialog.textContent).toContain("modifie 24 cellule(s) sur 5 ligne(s)");
    expect(calls).toHaveLength(0);
    await flush(() => {
      fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(calls).toHaveLength(0);
  });

  it("confirmer envoie les cinq changements", async () => {
    const { container, calls } = setup();
    focusCell(container, 0, 1);
    await paste(BIG);
    await flush(() => {
      fireEvent.click(screen.getByRole("button", { name: "Confirmer" }));
    });
    expect(calls[0]?.changes).toHaveLength(5);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("le seuil est un paramètre : 25 cellules passent sans confirmation si confirmPasteAbove=25", async () => {
    const { container, calls } = setup({ confirmPasteAbove: 25 });
    focusCell(container, 0, 1);
    await paste(BIG);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(calls).toHaveLength(1);
  });

  it("résultat partiel côté serveur : affiché ligne par ligne, jamais présenté comme un succès", async () => {
    const commit = fakeCommit(() => [
      { rowId: "c-1", status: "ok" },
      { rowId: "c-2", status: "stale" },
      { rowId: "c-3", status: "rejected", message: "Montant refusé par le serveur." },
      { rowId: "c-4", status: "network" },
    ]);
    const { container } = setup({ confirmPasteAbove: 100 }, "fr", commit);
    focusCell(container, 0, 1);
    await paste(BIG);
    const status = container.querySelector('[role="alert"][data-edit-notice]');
    expect(status).not.toBeNull();
    const text = status?.textContent ?? "";
    expect(text).toContain("Lignes modifiées : 1. Lignes refusées ou non confirmées : 4.");
    expect(text).toContain("L’opération n’est pas réussie en entier");
    expect(text).toContain("Ligne 1 : modifiée.");
    expect(text).toContain("Ligne 2 : modifiée ailleurs, rien n’a été écrit.");
    expect(text).toContain("Ligne 3 : Montant refusé par le serveur.");
    expect(text).toContain("Ligne 4 : échec réseau, non confirmée.");
    expect(text).toContain("Ligne 5 : résultat inconnu, à vérifier.");
  });

  it("un succès complet est annoncé poliment (status), pas en alerte", async () => {
    const { container } = setup();
    focusCell(container, 0, 1);
    await paste("A");
    expect(container.querySelector('[role="status"][data-edit-notice]')?.textContent).toContain("Lignes modifiées : 1.");
    expect(container.querySelector('[role="alert"]')).toBeNull();
  });
});

describe("9. aller-retour copier → coller", () => {
  it.each(["fr", "en"] as const)("%s : tout copier puis recoller ne change rien (aucun appel)", async (language) => {
    const { container, calls } = setup({}, language);
    await select(container, 0, 1, 4, 4); // les cinq colonnes modifiables, les cinq lignes
    const data = copy();
    const text = (data.setData.mock.calls[0] as [string, string])[1];
    await paste(text);
    expect(calls).toHaveLength(0);
    expect(notice(container)).toBe(language === "fr" ? fr.dataTable.edit.notice.nothing_to_change : "No value to change.");
  });

  it("une ligne aux valeurs piégées (tabulation, guillemets, accents) recollée sur une autre : identique", async () => {
    const { container, calls } = setup();
    await select(container, 2, 1, 0, 4);
    const text = (copy().setData.mock.calls[0] as [string, string])[1];
    focusCell(container, 0, 1);
    await paste(text);
    expect(calls[0]?.changes[0]?.values).toEqual({ name: 'Chez "Paul"\tSARL', city: "Kolwezi", status: "inactive", limit: "0", since: "2026-02-20" });
  });
});

describe("10. effacer", () => {
  it.each(["Delete", "Backspace"])("%s : refusé avec not_clearable sur une colonne non déclarée clearable", async (name) => {
    const { container, calls } = setup();
    focusCell(container, 0, 1);
    await key(name);
    expect(calls).toHaveLength(0);
    expect(notice(container)).toBe(fr.dataTable.errors.not_clearable);
    expect(cellAt(container, 0, 1).textContent).toBe("Société Kasaï Négo");
  });

  it("colonne clearable : Suppr envoie null", async () => {
    const { container, calls } = setup();
    focusCell(container, 0, 2);
    await key("Delete");
    expect(calls[0]?.changes).toEqual([{ rowId: "c-1", version: "v1", values: { city: null } }]);
  });

  it("une plage qui contient une colonne non effaçable : tout est refusé", async () => {
    const { container, calls } = setup();
    focusCell(container, 0, 2);
    await key("ArrowRight", { shiftKey: true });
    await key("Delete");
    expect(calls).toHaveLength(0);
    expect(screen.getByRole("alert").textContent).toContain(fr.dataTable.errors.not_clearable);
  });

  it("colonne en lecture seule : read_only_cell", async () => {
    const { container } = setup();
    focusCell(container, 0, 0);
    await key("Delete");
    expect(notice(container)).toBe(fr.dataTable.errors.read_only_cell);
  });

  it("hors ligne : refusé", async () => {
    const { container, calls } = setup({ editingDisabled: true });
    focusCell(container, 0, 2);
    await key("Delete");
    expect(calls).toHaveLength(0);
    expect(notice(container)).toBe(fr.dataTable.edit.notice.editing_disabled);
  });
});

describe("envoi en cours : un seul à la fois", () => {
  it("un collage pendant un envoi est refusé (« déjà en cours »)", async () => {
    let release: (value: ReturnType<typeof ok>) => void = () => undefined;
    const pending = new Promise<ReturnType<typeof ok>>((resolve) => {
      release = resolve;
    });
    const commit = fakeCommit(() => pending);
    const { container, calls } = setup({}, "fr", commit);
    focusCell(container, 0, 1);
    await paste("A");
    await paste("B");
    expect(calls).toHaveLength(1);
    expect(notice(container)).toBe(fr.dataTable.edit.notice.busy);
    await act(async () => {
      release(ok("c-1"));
      await pending;
    });
  });
});
