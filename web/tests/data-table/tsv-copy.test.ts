import { describe, expect, it } from "vitest";

import { neutralizeFormula, restoreFormula, serializeTsv, toTsv } from "@/components/data-table/core/tsv";

import { columns, line } from "./fixtures";

describe("TSV : copie", () => {
  it("entoure les champs difficiles et termine chaque ligne par CRLF", () => {
    expect(serializeTsv([["a\tb", 'dit "oui"', "l1\nl2", "", "é 漢 🙂"]])).toBe(
      '"a\tb"\t"dit ""oui"""\t"l1\nl2"\t\té 漢 🙂\r\n',
    );
    expect(serializeTsv([])).toBe("");
  });

  it.each(["=1+1", "+33", "-remise", "@nom", "\tx", "\rx", "\nx", " =x"])(
    "neutralise %j de façon réversible",
    (text) => {
      expect(neutralizeFormula(text)).toBe(`'${text}`);
      expect(restoreFormula(neutralizeFormula(text))).toBe(text);
    },
  );

  it("laisse intacts les textes ordinaires", () => {
    for (const text of ["Ciment", "'citation'", "a=b", ""]) {
      expect(neutralizeFormula(text)).toBe(text);
      expect(restoreFormula(text)).toBe(text);
    }
  });

  it("neutralise un texte mais pas un montant négatif", () => {
    const rows = [line("1", { label: "=HYPERLINK(1)", amount: "-5.00" })];
    expect(toTsv(rows, columns.slice(0, 2), "fr")).toBe("'=HYPERLINK(1)\t-5,00\r\n");
    expect(toTsv(rows, columns.slice(0, 2), "en", { headers: true })).toBe(
      "label\tamount\r\n'=HYPERLINK(1)\t-5.00\r\n",
    );
  });
});
