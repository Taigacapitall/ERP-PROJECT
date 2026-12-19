// @vitest-environment jsdom
import { act, fireEvent, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { fr } from "@/i18n/locales/fr";

import { useGridEnvironment } from "../grid/harness";

import { CUSTOMERS, deferred, fakeCommit, ok } from "./fixtures";
import { cellAt, editor, focusCell, key, mustEditor, notice, setup, typeInto, flush } from "./helpers";

useGridEnvironment();

describe("1. ouverture", () => {
  it.each([
    ["F2", async () => { await key("F2"); }],
    ["Entrée", async () => { await key("Enter"); }],
  ])("%s ouvre l'éditeur, focalisé, avec la valeur courante", async (_name, open) => {
    const { container } = setup();
    focusCell(container, 0, 1);
    await open();
    const input = mustEditor(container);
    expect(input.value).toBe("Société Kasaï Négo");
    expect(document.activeElement).toBe(input);
    expect(input.getAttribute("aria-label")).toBe("Modifier : Nom, ligne 1");
  });

  it("double-clic ouvre l'éditeur", async () => {
    const { container } = setup();
    const cell = focusCell(container, 1, 1);
    await flush(() => {
      fireEvent.doubleClick(cell);
    });
    expect(mustEditor(container).value).toBe("Étoile du Sud");
  });

  it("la frappe directe REMPLACE le contenu", async () => {
    const { container } = setup();
    focusCell(container, 0, 1);
    await key("z");
    expect(mustEditor(container).value).toBe("z");
  });

  it("montant : valeur de la langue ; date : format local ; liste : un select", async () => {
    const { container } = setup();
    focusCell(container, 0, 4);
    await key("F2");
    expect(mustEditor(container).value).toBe("1240,00");
    await key("Escape");
    focusCell(container, 0, 5);
    await key("F2");
    expect(mustEditor(container).value).toBe("10/03/2026");
    await key("Escape");
    focusCell(container, 0, 3);
    await key("F2");
    const select = editor(container);
    expect(select?.tagName).toBe("SELECT");
    expect((select as HTMLSelectElement).value).toBe("active");
  });

  it("cellule non modifiable : refus annoncé, aucun éditeur", async () => {
    const { container } = setup();
    focusCell(container, 0, 0);
    await key("F2");
    expect(editor(container)).toBeNull();
    expect(notice(container)).toBe(fr.dataTable.errors.read_only_cell);
  });

  it("hors ligne (editingDisabled) : refus annoncé, aucun éditeur, aucun envoi", async () => {
    const { container, calls } = setup({ editingDisabled: true });
    focusCell(container, 0, 1);
    await key("F2");
    await key("x");
    expect(editor(container)).toBeNull();
    expect(notice(container)).toBe(fr.dataTable.edit.notice.editing_disabled);
    expect(calls).toHaveLength(0);
  });

  it("sans onCommit, la grille reste en lecture seule et ne dit rien", async () => {
    const { container } = setup({ onCommit: undefined });
    focusCell(container, 0, 1);
    await key("F2");
    await key("x");
    expect(editor(container)).toBeNull();
    expect(notice(container)).toBe("");
  });
});

describe("2. valider, annuler", () => {
  it("Entrée valide et descend ; la valeur n'apparaît pas tant que l'écran n'a pas renvoyé les lignes", async () => {
    const { container, calls } = setup();
    focusCell(container, 0, 1);
    await key("F2");
    await typeInto(mustEditor(container), "Nouveau nom");
    await key("Enter");
    expect(calls).toHaveLength(1);
    expect(calls[0]?.changes).toEqual([{ rowId: "c-1", version: "v1", values: { name: "Nouveau nom" } }]);
    expect(editor(container)).toBeNull();
    expect(document.activeElement).toBe(cellAt(container, 1, 1));
    expect(cellAt(container, 0, 1).textContent).toBe("Société Kasaï Négo"); // écriture pessimiste
    expect(notice(container)).toBe(fr.dataTable.edit.notice.saved);
  });

  it("Tab valide et va à droite ; Maj+Tab à gauche ; Maj+Entrée monte", async () => {
    const { container } = setup();
    focusCell(container, 1, 2);
    await key("F2");
    await typeInto(mustEditor(container), "Goma");
    await key("Tab");
    expect(document.activeElement).toBe(cellAt(container, 1, 3));
    await key("F2");
    expect(editor(container)?.tagName).toBe("SELECT");
    await key("Escape");
    await key("F2");
    await key("Tab", { shiftKey: true });
    expect(document.activeElement).toBe(cellAt(container, 1, 2));
    await key("F2");
    await key("Enter", { shiftKey: true });
    expect(document.activeElement).toBe(cellAt(container, 0, 2));
  });

  it("Échap annule sans rien envoyer et rend le focus à la cellule", async () => {
    const { container, calls } = setup();
    focusCell(container, 2, 1);
    await key("F2");
    await typeInto(mustEditor(container), "Autre");
    await key("Escape");
    expect(editor(container)).toBeNull();
    expect(document.activeElement).toBe(cellAt(container, 2, 1));
    expect(calls).toHaveLength(0);
  });

  it("valeur inchangée : on ferme et on avance, sans appel", async () => {
    const { container, calls } = setup();
    focusCell(container, 0, 1);
    await key("F2");
    await key("Enter");
    expect(calls).toHaveLength(0);
    expect(document.activeElement).toBe(cellAt(container, 1, 1));
  });

  it("perte de focus : valide si la valeur a changé et si la forme est valide", async () => {
    const { container, calls } = setup();
    focusCell(container, 0, 4);
    await key("F2");
    const input = mustEditor(container);
    await typeInto(input, "99,5");
    await flush(() => {
      fireEvent.blur(input);
    });
    expect(calls[0]?.changes[0]?.values).toEqual({ limit: "99.5" });
    expect(editor(container)).toBeNull();
  });

  it("perte de focus : valeur inchangée = on ferme sans appel ; valeur invalide = l'éditeur reste ouvert avec l'erreur", async () => {
    const { container, calls } = setup();
    focusCell(container, 0, 4);
    await key("F2");
    await flush(() => {
      fireEvent.blur(mustEditor(container));
    });
    expect(editor(container)).toBeNull();
    focusCell(container, 0, 4);
    await key("F2");
    const input = mustEditor(container);
    await typeInto(input, "abc");
    await flush(() => {
      fireEvent.blur(input);
    });
    expect(mustEditor(container).getAttribute("aria-invalid")).toBe("true");
    expect(calls).toHaveLength(0);
  });
});

describe("3. forme : rien n'est envoyé", () => {
  it.each([
    [4, "abc", "invalid_decimal"],
    [4, "12.50", "ambiguous_decimal"],
    [4, "100 EUR", "currency_mismatch"],
    [5, "31/02/2026", "invalid_date"],
    [5, "01/02/26", "two_digit_year"],
    [1, "", "not_clearable"],
  ] as const)("colonne %s, saisie %j : %s", async (column, text, code) => {
    const { container, calls } = setup();
    focusCell(container, 0, column);
    await key("F2");
    const input = mustEditor(container);
    await typeInto(input, text);
    await key("Enter");
    expect(calls).toHaveLength(0);
    const field = mustEditor(container);
    expect(field.getAttribute("aria-invalid")).toBe("true");
    const message = document.getElementById(field.getAttribute("aria-describedby") ?? "");
    expect(message?.textContent).toBe(fr.dataTable.errors[code]);
    expect(message?.getAttribute("role")).toBe("alert");
    expect(document.activeElement).toBe(field);
  });

  it("corriger la saisie efface l'erreur", async () => {
    const { container } = setup();
    focusCell(container, 0, 4);
    await key("F2");
    await typeInto(mustEditor(container), "abc");
    await key("Enter");
    await typeInto(mustEditor(container), "10");
    expect(mustEditor(container).getAttribute("aria-invalid")).toBeNull();
    expect(mustEditor(container).getAttribute("aria-describedby")).toBeNull();
  });

  it("l'erreur n'est jamais portée par la couleur seule : icône et texte", async () => {
    const { container } = setup();
    focusCell(container, 0, 4);
    await key("F2");
    await typeInto(mustEditor(container), "abc");
    await key("Enter");
    expect(cellAt(container, 0, 4).querySelector("svg")).not.toBeNull();
    expect(cellAt(container, 0, 4).dataset.edit).toBe("problem");
    expect(screen.getByRole("alert").textContent).toBe(fr.dataTable.errors.invalid_decimal);
  });
});

describe("4. résultats de onCommit", () => {
  async function submit(commit: ReturnType<typeof fakeCommit>) {
    const view = setup({}, "fr", commit);
    focusCell(view.container, 0, 1);
    await key("F2");
    await typeInto(mustEditor(view.container), "Changé");
    await key("Enter");
    return view;
  }

  it("412 : « modifié ailleurs », la saisie est conservée, jamais d'écrasement", async () => {
    const { container, calls } = await submit(fakeCommit((c) => c.map((x) => ({ rowId: x.rowId, status: "stale" as const }))));
    expect(calls).toHaveLength(1);
    const input = mustEditor(container);
    expect(input.value).toBe("Changé");
    expect(screen.getByRole("alert").textContent).toBe(fr.dataTable.edit.problem.stale);
    expect(cellAt(container, 0, 1).dataset.edit).toBe("problem");
  });

  it("422 : le message traduit par l'écran est affiché", async () => {
    const { container } = await submit(fakeCommit((c) => c.map((x) => ({ rowId: x.rowId, status: "rejected" as const, message: "Nom déjà utilisé." }))));
    expect(screen.getByRole("alert").textContent).toBe("Nom déjà utilisé.");
    expect(mustEditor(container).getAttribute("aria-invalid")).toBe("true");
  });

  it("réseau (promesse rejetée) : éditeur ouvert, saisie conservée, nouvelle tentative possible", async () => {
    let attempt = 0;
    const commit = fakeCommit((c) => {
      attempt += 1;
      if (attempt === 1) throw new Error("coupé");
      return ok(...c.map((x) => x.rowId));
    });
    const { container, calls } = await submit(commit);
    expect(calls).toHaveLength(1);
    expect(screen.getByRole("alert").textContent).toBe(fr.dataTable.edit.problem.network);
    expect(mustEditor(container).value).toBe("Changé");
    await key("Enter");
    expect(calls).toHaveLength(2);
    expect(editor(container)).toBeNull();
  });

  it("réponse sans la ligne : résultat inconnu, jamais un succès", async () => {
    const { container } = await submit(fakeCommit(() => []));
    expect(screen.getByRole("alert").textContent).toBe(fr.dataTable.edit.problem.unknown);
    expect(editor(container)).not.toBeNull();
  });

  it("pas de double soumission : Entrée répété pendant l'envoi n'envoie rien", async () => {
    const wait = deferred();
    const commit = fakeCommit(() => wait.promise);
    const { container, calls } = await submit(commit);
    const input = mustEditor(container);
    expect(cellAt(container, 0, 1).dataset.edit).toBe("sending");
    expect(input.getAttribute("aria-busy")).toBe("true");
    expect(input.readOnly).toBe(true);
    await key("Enter");
    await key("Enter");
    await typeInto(input, "Autre chose");
    expect(calls).toHaveLength(1);
    expect(input.value).toBe("Changé");
    await act(async () => {
      wait.release(ok("c-1"));
      await wait.promise;
    });
    expect(editor(container)).toBeNull();
    expect(calls).toHaveLength(1);
  });

  it("Échap pendant l'envoi : l'AbortSignal est déclenché et l'éditeur se ferme avec une mise en garde", async () => {
    const wait = deferred();
    const commit = fakeCommit(() => wait.promise);
    const { container, calls } = await submit(commit);
    expect(calls[0]?.signal.aborted).toBe(false);
    await key("Escape");
    expect(calls[0]?.signal.aborted).toBe(true);
    await act(async () => {
      wait.release([]);
      await wait.promise;
    });
    expect(editor(container)).toBeNull();
    expect(notice(container)).toBe(fr.dataTable.edit.notice.aborted);
  });

  it("la version lue de la ligne accompagne le changement", async () => {
    const { calls } = await submit(fakeCommit());
    expect(calls[0]?.changes[0]?.version).toBe("v1");
  });
});

describe("liste, effacement par l'éditeur", () => {
  it("liste : le changement part avec la valeur d'option, pas le libellé", async () => {
    const { container, calls } = setup();
    focusCell(container, 0, 3);
    await key("F2");
    await flush(() => {
      fireEvent.change(editor(container) as HTMLSelectElement, { target: { value: "inactive" } });
    });
    await key("Enter");
    expect(calls[0]?.changes[0]?.values).toEqual({ status: "inactive" });
  });

  it("colonne effaçable : un texte vide envoie null", async () => {
    const { container, calls } = setup();
    focusCell(container, 0, 2);
    await key("F2");
    await typeInto(mustEditor(container), "");
    await key("Enter");
    expect(calls[0]?.changes[0]?.values).toEqual({ city: null });
    expect(CUSTOMERS[0]?.city).toBe("Lubumbashi");
  });
});
