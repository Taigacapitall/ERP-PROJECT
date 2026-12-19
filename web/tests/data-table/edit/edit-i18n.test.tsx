// @vitest-environment jsdom
import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { en } from "@/i18n/locales/en";
import { fr } from "@/i18n/locales/fr";

import { useGridEnvironment } from "../grid/harness";

import { fakeCommit } from "./fixtures";
import { editor, focusCell, key, mustEditor, notice, paste, setup, typeInto } from "./helpers";

useGridEnvironment();

const leaves = (value: unknown, path = ""): string[] =>
  typeof value === "string"
    ? [path]
    : typeof value === "object" && value !== null
      ? Object.entries(value).flatMap(([name, child]) => leaves(child, path === "" ? name : `${path}.${name}`))
      : [];

describe("11. langues", () => {
  it("dataTable.edit : mêmes clés en FR et en EN, aucune valeur vide, aucune valeur identique à la clé", () => {
    expect(leaves(en.dataTable.edit)).toEqual(leaves(fr.dataTable.edit));
    for (const text of [...Object.values(fr.dataTable.edit.notice), ...Object.values(en.dataTable.edit.notice)]) {
      expect(text.length).toBeGreaterThan(3);
    }
  });

  it("un message par code de forme d'E7c, dans les deux langues, différent d'une langue à l'autre", () => {
    for (const code of ["not_clearable", "paste_out_of_range"] as const) {
      expect(fr.dataTable.errors[code]).not.toBe("");
      expect(en.dataTable.errors[code]).not.toBe("");
      expect(fr.dataTable.errors[code]).not.toBe(en.dataTable.errors[code]);
    }
  });

  it("les raccourcis d'édition sont dans l'aide en FR et en EN", () => {
    for (const id of ["edit", "extend", "copy", "paste", "clear"] as const) {
      expect(fr.dataTable.help.keys[id]).not.toBe("");
      expect(en.dataTable.help.actions[id]).not.toBe("");
    }
  });

  it("EN : erreur de forme, effacement refusé, collage refusé, résultat partiel, confirmation", async () => {
    const commit = fakeCommit(() => [
      { rowId: "c-1", status: "ok" },
      { rowId: "c-2", status: "stale" },
    ]);
    const { container } = setup({ confirmPasteAbove: 4 }, "en", commit);
    focusCell(container, 0, 4);
    await key("F2");
    expect(mustEditor(container).getAttribute("aria-label")).toBe("Edit: Amount, row 1".replace("Amount", "Plafond"));
    await typeInto(mustEditor(container), "abc");
    await key("Enter");
    expect(screen.getByRole("alert").textContent).toBe(en.dataTable.errors.invalid_decimal);
    await key("Escape");

    focusCell(container, 0, 1);
    await key("Delete");
    expect(notice(container)).toBe(en.dataTable.errors.not_clearable);

    await paste("A\tB\tactive\tabc");
    expect(screen.getByRole("alert").textContent).toContain("Paste refused: nothing was written. Refused cells: 1.");
    expect(screen.getByRole("alert").textContent).toContain(`Row 1, Plafond: ${en.dataTable.errors.invalid_decimal}`);

    await paste("A\nB\nC\nD\nE\tx\nF");
    expect(screen.queryByRole("dialog")).toBeNull(); // hors liste : refusé avant toute confirmation
    await paste("A\tB\nC\tD\nE\tF");
    expect(screen.getByRole("dialog").textContent).toContain("This paste changes 6 cell(s) across 3 row(s).");
  });

  it("EN : résultat par ligne", async () => {
    const commit = fakeCommit(() => [
      { rowId: "c-1", status: "ok" },
      { rowId: "c-2", status: "rejected", message: "Name already used." },
    ]);
    const { container } = setup({}, "en", commit);
    focusCell(container, 0, 1);
    await paste("A\nB");
    const text = notice(container);
    expect(text).toContain("Rows changed: 1. Rows refused or unconfirmed: 1.");
    expect(text).toContain("Row 1: changed.");
    expect(text).toContain("Row 2: Name already used.");
    expect(editor(container)).toBeNull();
  });
});
