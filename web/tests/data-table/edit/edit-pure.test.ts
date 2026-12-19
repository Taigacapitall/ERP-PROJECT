import { describe, expect, it } from "vitest";

import { copyText, plainText } from "@/components/data-table/edit/clipboard";
import { runCommit } from "@/components/data-table/edit/commit";
import { planClear, planEdits } from "@/components/data-table/edit/paste";
import { boundsOf, clampRange, fullRange, isSingle, spanOfRow } from "@/components/data-table/edit/range";
import { editorText, parseEdit, sameValue, wireValue } from "@/components/data-table/edit/value";
import { cellValue, PASTE_LIMITS } from "@/components/data-table/core";

import { COLUMNS, CUSTOMERS, getRowId, getRowVersion, type Customer } from "./fixtures";

const col = (id: string) => {
  const found = COLUMNS.find((c) => c.id === id);
  if (found === undefined) throw new Error(id);
  return found;
};
const first = CUSTOMERS[0] as Customer;
const context = { rows: CUSTOMERS, columns: COLUMNS, getRowId, getRowVersion };
const paste = (text: string, row = 0, column = 1, language: "fr" | "en" = "fr") =>
  planEdits(text, { ...context, language, anchor: { row, column } });

describe("parseEdit : la forme d'une saisie", () => {
  it("texte pris tel quel (une apostrophe tapée reste une apostrophe)", () => {
    expect(parseEdit(col("name"), first, "'=x", "fr")).toEqual({ ok: true, value: { kind: "text", value: "'=x" } });
  });
  it("montant français et anglais, devise de la ligne", () => {
    expect(parseEdit(col("limit"), first, "1 240,50", "fr")).toEqual({ ok: true, value: { kind: "amount", value: "1240.50", currency: "USD" } });
    expect(parseEdit(col("limit"), first, "1,240.50", "en")).toEqual({ ok: true, value: { kind: "amount", value: "1240.50", currency: "USD" } });
  });
  it.each([
    ["abc", "invalid_decimal"],
    ["12.50", "ambiguous_decimal"],
    ["100 EUR", "currency_mismatch"],
  ])("montant %s refusé : %s", (input, code) => {
    expect(parseEdit(col("limit"), first, input, "fr")).toEqual({ ok: false, code });
  });
  it("date impossible, année sur deux chiffres, ISO acceptée", () => {
    expect(parseEdit(col("since"), first, "31/02/2026", "fr")).toEqual({ ok: false, code: "invalid_date" });
    expect(parseEdit(col("since"), first, "01/02/26", "fr")).toEqual({ ok: false, code: "two_digit_year" });
    expect(parseEdit(col("since"), first, "2026-02-01", "fr")).toEqual({ ok: true, value: { kind: "date", value: "2026-02-01" } });
    expect(parseEdit(col("since"), first, "01/02/2026", "fr")).toEqual({ ok: true, value: { kind: "date", value: "2026-02-01" } });
  });
  it("liste : seule une valeur d'option est acceptée", () => {
    expect(parseEdit(col("status"), first, "inactive", "fr")).toEqual({ ok: true, value: { kind: "enum", value: "inactive" } });
    expect(parseEdit(col("status"), first, "zzz", "fr")).toEqual({ ok: false, code: "unknown_option" });
  });
  it("vide = effacement : refusé sauf colonne clearable (not_clearable)", () => {
    expect(parseEdit(col("name"), first, "", "fr")).toEqual({ ok: false, code: "not_clearable" });
    expect(parseEdit(col("limit"), first, "  ", "fr")).toEqual({ ok: false, code: "not_clearable" });
    expect(parseEdit(col("city"), first, "", "fr")).toEqual({ ok: true, value: { kind: "empty" } });
  });
  it("colonne non modifiable", () => {
    expect(parseEdit(col("code"), first, "X", "fr")).toEqual({ ok: false, code: "read_only_cell" });
  });
});

describe("editorText : relisible par parseEdit", () => {
  it.each(["name", "city", "status", "limit", "since"])("%s : le texte proposé redonne la même valeur", (id) => {
    for (const language of ["fr", "en"] as const) {
      for (const customer of CUSTOMERS) {
        const column = col(id);
        const current = cellValue(column, customer);
        if (current.kind === "empty") continue;
        const parsed = parseEdit(column, customer, editorText(column, customer, language), language);
        expect(parsed.ok && sameValue(parsed.value, current), `${id} ${customer.id} ${language}`).toBe(true);
      }
    }
  });
  it("montant dans la langue ; date locale ; option = valeur", () => {
    expect(editorText(col("limit"), first, "fr")).toBe("1240,00");
    expect(editorText(col("limit"), first, "en")).toBe("1240.00");
    expect(editorText(col("since"), first, "fr")).toBe("10/03/2026");
    expect(editorText(col("status"), first, "fr")).toBe("active");
  });
});

describe("sameValue et wireValue", () => {
  it("100 = 100.00 (montant) mais 007 ≠ 7 (texte)", () => {
    expect(sameValue({ kind: "amount", value: "100", currency: "USD" }, { kind: "amount", value: "100.00", currency: "USD" })).toBe(true);
    expect(sameValue({ kind: "text", value: "007" }, { kind: "text", value: "7" })).toBe(false);
    expect(sameValue({ kind: "empty" }, { kind: "empty" })).toBe(true);
    expect(sameValue({ kind: "empty" }, { kind: "text", value: "" })).toBe(false);
  });
  it("valeurs canoniques ; vide = null", () => {
    expect(wireValue({ kind: "amount", value: "1.50", currency: "USD" })).toBe("1.50");
    expect(wireValue({ kind: "empty" })).toBeNull();
  });
});

describe("planEdits : tout ou rien sur la forme", () => {
  it("plan exact, regroupé par ligne avec la version lue", () => {
    const plan = paste("Alpha\tNairobi\nBeta\tKolwezi");
    expect(plan).toEqual({
      ok: true,
      plan: {
        cellCount: 4,
        unchangedCount: 0,
        changes: [
          { rowId: "c-1", version: "v1", values: { name: "Alpha", city: "Nairobi" } },
          { rowId: "c-2", version: "v2", values: { name: "Beta", city: "Kolwezi" } },
        ],
      },
    });
  });
  it("collage sur trois lignes = trois changements ; deux cellules d'une ligne = un seul", () => {
    const three = paste("A\nB\nC");
    expect(three.ok && three.plan.changes.map((c) => c.rowId)).toEqual(["c-1", "c-2", "c-3"]);
    const one = paste("A\tB");
    expect(one.ok && one.plan.changes).toHaveLength(1);
  });
  it("une seule cellule invalide : RIEN n'est écrit, la liste donne ligne, colonne, code", () => {
    const plan = paste("Alpha\tNairobi\tactive\tabc");
    expect(plan.ok).toBe(false);
    if (plan.ok) return;
    expect(plan.issues).toEqual([{ row: 0, column: 4, columnId: "limit", code: "invalid_decimal" }]);
    expect(plan.issueCount).toBe(1);
  });
  it("hors de la liste : paste_out_of_range (aucune ligne ajoutée) ; colonne non modifiable : read_only_cell", () => {
    const out = paste("A\nB", 4, 1);
    expect(out.ok).toBe(false);
    expect(!out.ok && out.issues.map((i) => i.code)).toEqual(["paste_out_of_range"]);
    const readOnly = paste("X", 0, 0);
    expect(!readOnly.ok && readOnly.issues[0]?.code).toBe("read_only_cell");
    const wide = paste("a\tb\tc\td\te\tf", 0, 1);
    expect(!wide.ok && wide.issues.some((i) => i.code === "paste_out_of_range")).toBe(true);
  });
  it("devise étrangère refusée", () => {
    const plan = paste("100 EUR", 0, 4);
    expect(!plan.ok && plan.issues[0]?.code).toBe("currency_mismatch");
  });
  it("cellule vide collée dans une colonne non effaçable : not_clearable ; effaçable : null", () => {
    const refused = paste("\tx");
    expect(!refused.ok && refused.issues[0]?.code).toBe("not_clearable");
    const cleared = paste("Alpha\t", 0, 1);
    expect(cleared.ok && cleared.plan.changes[0]?.values).toEqual({ name: "Alpha", city: null });
  });
  it("les cellules déjà égales ne sont pas renvoyées", () => {
    const plan = paste("Société Kasaï Négo\tLubumbashi");
    expect(plan).toEqual({ ok: true, plan: { changes: [], cellCount: 0, unchangedCount: 2 } });
  });
  it("une cellule collée = une seule cellule (la taille d'une plage n'est pas connue du plan)", () => {
    const plan = paste("Z");
    expect(plan.ok && plan.plan.cellCount).toBe(1);
  });
  it("plafonds d'E7a : trop de cellules, trop d'octets, guillemet non refermé", () => {
    const small = { ...PASTE_LIMITS, maxCells: 3 };
    const text = "a\tb\tc\td";
    const result = planEdits(text, { ...context, language: "fr", anchor: { row: 0, column: 1 }, limits: small });
    expect(result).toEqual({ ok: false, code: "paste_too_large", issues: [], issueCount: 0 });
    const bytes = planEdits("aaaa", { ...context, language: "fr", anchor: { row: 0, column: 1 }, limits: { maxCells: 10, maxBytes: 3 } });
    expect(!bytes.ok && bytes.code).toBe("paste_too_large");
    const quote = paste('"abc');
    expect(!quote.ok && quote.code).toBe("unterminated_quote");
  });
  it("la liste d'erreurs est bornée mais le total reste exact", () => {
    const many = Array.from({ length: 500 }, () => "a").join("\n");
    const plan = planEdits(many, { rows: Array.from({ length: 500 }, () => first), columns: COLUMNS, getRowId: () => "same", language: "fr", anchor: { row: 0, column: 0 } });
    expect(!plan.ok && plan.issues).toHaveLength(200);
    expect(!plan.ok && plan.issueCount).toBe(500);
  });
});

describe("planClear", () => {
  it("refusé tant qu'une colonne n'est pas clearable ; accepté sur une colonne clearable", () => {
    const refused = planClear(boundsOf({ anchor: { row: 0, column: 1 }, focus: { row: 1, column: 2 } }), context);
    expect(!refused.ok && refused.issues.map((i) => i.code)).toEqual(["not_clearable", "not_clearable"]);
    const fine = planClear({ top: 0, bottom: 1, left: 2, right: 2 }, context);
    expect(fine.ok && fine.plan.changes).toEqual([{ rowId: "c-1", version: "v1", values: { city: null } }]);
    const readOnly = planClear({ top: 0, bottom: 0, left: 0, right: 0 }, context);
    expect(!readOnly.ok && readOnly.issues[0]?.code).toBe("read_only_cell");
  });
});

describe("runCommit : jamais de succès présumé", () => {
  const changes = [
    { rowId: "a", version: null, values: {} },
    { rowId: "b", version: null, values: {} },
  ];
  const signal = new AbortController().signal;
  it("une réponse par ligne ; ligne absente = inconnue", async () => {
    const report = await runCommit(() => Promise.resolve([{ rowId: "a", status: "ok" }]), changes, signal);
    expect(report.rows.map((r) => r.status)).toEqual(["ok", "unknown"]);
    expect(report.counts).toMatchObject({ ok: 1, unknown: 1 });
  });
  it("412, 422 avec message, réseau", async () => {
    const report = await runCommit(
      () => Promise.resolve([{ rowId: "a", status: "stale" }, { rowId: "b", status: "rejected", message: "Refusé", columnId: "name" }]),
      changes,
      signal,
    );
    expect(report.rows).toEqual([{ rowId: "a", status: "stale" }, { rowId: "b", status: "rejected", message: "Refusé", columnId: "name" }]);
  });
  it("promesse rejetée = réseau ; annulation = aborted", async () => {
    const failed = await runCommit(() => Promise.reject(new Error("réseau")), changes, signal);
    expect(failed.rows.map((r) => r.status)).toEqual(["network", "network"]);
    const controller = new AbortController();
    controller.abort();
    const aborted = await runCommit(() => Promise.reject(new DOMException("x", "AbortError")), changes, controller.signal);
    expect(aborted.rows.map((r) => r.status)).toEqual(["aborted", "aborted"]);
  });
});

describe("presse-papiers et plage", () => {
  it("text/plain seulement : le HTML n'est jamais lu", () => {
    const seen: string[] = [];
    const data = { getData: (type: string) => { seen.push(type); return type === "text/plain" ? "texte" : "<img src=x onerror=alert(1)>"; } };
    expect(plainText(data)).toBe("texte");
    expect(seen).toEqual(["text/plain"]);
    expect(plainText({ getData: () => "" })).toBeNull();
    expect(plainText(null)).toBeNull();
  });
  it("copie : TSV exact sans en-têtes, formule neutralisée, séparateur en paramètre", () => {
    const bounds = { top: 0, bottom: 1, left: 1, right: 4 };
    expect(copyText(CUSTOMERS, COLUMNS, bounds, "fr")).toBe("Société Kasaï Négo\tLubumbashi\tactive\t1240,00\r\nÉtoile du Sud\t\tactive\t500,50\r\n".replace(/active/g, "Actif"));
    expect(copyText(CUSTOMERS, COLUMNS, bounds, "fr", ".")).toContain("1240.00");
    const formula = [{ ...first, name: "=SOMME(A1)" }];
    expect(copyText(formula, COLUMNS, { top: 0, bottom: 0, left: 1, right: 1 }, "fr")).toBe("'=SOMME(A1)\r\n");
  });
  it("aller-retour copier → coller : valeurs identiques (accents, tabulation, guillemets, montants, dates)", () => {
    for (const language of ["fr", "en"] as const) {
      const bounds = { top: 0, bottom: CUSTOMERS.length - 1, left: 1, right: 5 };
      const tsv = copyText(CUSTOMERS, COLUMNS, bounds, language);
      const plan = planEdits(tsv, { ...context, language, anchor: { row: 0, column: 1 } });
      // Les colonnes non effaçables vides n'existent pas dans le jeu : tout est relu, rien ne change.
      expect(plan, language).toEqual({ ok: true, plan: { changes: [], cellCount: 0, unchangedCount: 25 } });
      // Collé sur une autre ligne, le texte reste identique octet pour octet.
      const shifted = planEdits(copyText(CUSTOMERS, COLUMNS, { top: 2, bottom: 2, left: 1, right: 5 }, language), { ...context, language, anchor: { row: 0, column: 1 } });
      expect(shifted.ok && shifted.plan.changes[0]?.values.name).toBe('Chez "Paul"\tSARL');
    }
  });
  it("plage : bornes, recadrage, étendue par ligne", () => {
    const range = { anchor: { row: 3, column: 2 }, focus: { row: 1, column: 4 } };
    expect(boundsOf(range)).toEqual({ top: 1, bottom: 3, left: 2, right: 4 });
    expect(spanOfRow(range, 2)).toEqual([2, 4]);
    expect(spanOfRow(range, 4)).toBeNull();
    expect(isSingle({ anchor: range.anchor, focus: range.anchor })).toBe(true);
    expect(fullRange(0, 3)).toBeNull();
    expect(clampRange(range, 2, 3)).toEqual({ anchor: { row: 1, column: 2 }, focus: { row: 1, column: 2 } });
  });
});
