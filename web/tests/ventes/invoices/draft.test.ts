import { describe, expect, it } from "vitest";

import { InvoiceDraftBuilder, issuesFromServer, suggestedDueDate } from "@/features/ventes/invoices/form/draft";
import { isBlock, LineSheet, MAX_LINES } from "@/features/ventes/invoices/form/lines";

const values = { customerId: "c", currency: "USD", invoiceDate: "2026-12-24", dueDate: "2027-01-23" } as const;
const builder = new InvoiceDraftBuilder("fr", "A");

function pasted(text: string): LineSheet {
  const result = LineSheet.initial().paste(0, "designation", text, "fr");
  if (!result.ok) throw new Error(result.reason);
  return result.sheet;
}

describe("feuille de lignes", () => {
  it("est immuable et garde toujours une ligne", () => {
    const first = LineSheet.initial();
    const second = first.add();
    expect([first.lines.length, second.lines.length]).toEqual([1, 2]);
    expect(first.remove(1).lines).toHaveLength(1);
    expect(first.untouched).toBe(true);
  });

  it("colle un bloc de tableur et crée les lignes manquantes", () => {
    const sheet = pasted("Câble\t2\t1 250,50\t10 %\r\n'=formule\t1\t3\r\n");
    expect(sheet.lines.map((line) => [line.designation, line.quantity, line.unitPrice, line.discount])).toEqual([
      ["Câble", "2", "1 250,50", "10"],
      ["=formule", "1", "3", ""],
    ]);
    expect(isBlock("a\tb")).toBe(true);
    expect(isBlock("un seul texte\n")).toBe(false);
  });

  it("refuse tout le collage au-delà de la limite", () => {
    const result = LineSheet.initial().paste(0, "designation", "x\r\n".repeat(MAX_LINES + 1), "fr");
    expect(result).toEqual({ ok: false, reason: "too_many_lines" });
  });
});

describe("brouillon", () => {
  it("traduit la saisie en chaînes décimales, sans ligne vide ni total", () => {
    const built = builder.build(values, pasted("Câble\t2\t1 250,50").add());
    expect(built.ok && built.payload.lines).toEqual([
      {
        item_code: null,
        designation: "Câble",
        quantity: "2",
        unit_price_ht: "1250.50",
        discount_percent: "0",
        tax_group: "A",
      },
    ]);
  });

  it("signale les champs manquants et les valeurs mal formées", () => {
    const built = builder.build({ ...values, customerId: "", dueDate: "" }, pasted("\t0\tabc"));
    expect(built).toMatchObject({
      ok: false,
      issues: {
        header: { customer: "required", dueDate: "required" },
        lines: { 1: { designation: "required", quantity: "not_positive", unitPrice: "invalid_number" } },
      },
    });
    expect(builder.build(values, LineSheet.initial())).toMatchObject({ issues: { header: { lines: "required" } } });
  });

  it("relie les pointeurs du serveur aux lignes réellement envoyées", () => {
    const issues = issuesFromServer(
      [{ pointer: "/body/lines/1/unit_price_ht" }, { pointer: "/due_date" }, { pointer: "/inconnu" }],
      [4, 7],
    );
    expect(issues).toEqual({ header: { dueDate: "server" }, lines: { 7: { unitPrice: "server" } } });
  });

  it("suggère l'échéance en jours calendaires", () => {
    expect(suggestedDueDate("2026-12-24", 30)).toBe("2027-01-23");
    expect(suggestedDueDate("", 30)).toBeNull();
  });
});
