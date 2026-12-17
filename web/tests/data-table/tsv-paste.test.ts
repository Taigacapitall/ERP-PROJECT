import { describe, expect, it } from "vitest";

import { parseTsv, serializeTsv } from "@/components/data-table/core/tsv";

import { random } from "./random";

const ok = (value: string[][]) => ({ ok: true, value });

describe("TSV : analyse", () => {
  it.each(["\r\n", "\n", "\r"])("accepte la fin de ligne %j", (eol) => {
    expect(parseTsv(`a\tb${eol}c\td${eol}`)).toEqual(ok([["a", "b"], ["c", "d"]]));
  });

  it("garde les lignes vides intermédiaires et les rangées irrégulières", () => {
    expect(parseTsv("a\r\n\r\nb\tc\td")).toEqual(ok([["a"], [""], ["b", "c", "d"]]));
    expect(parseTsv("a\r\n\r\n")).toEqual(ok([["a"], [""]]));
    expect(parseTsv("a\t")).toEqual(ok([["a", ""]]));
    expect(parseTsv("")).toEqual(ok([]));
  });

  it("lit les champs entre guillemets sur plusieurs lignes", () => {
    expect(parseTsv('"l1\r\nl2"\t"x""y"')).toEqual(ok([["l1\r\nl2", 'x"y']]));
  });

  it("garde tel quel un champ qui commence par un guillemet sans être entouré", () => {
    expect(parseTsv('"Chez Paul" SARL\tb')).toEqual(ok([['"Chez Paul" SARL', "b"]]));
  });

  it("refuse un guillemet jamais fermé", () => {
    expect(parseTsv('"abc\tdef')).toEqual({ ok: false, code: "unterminated_quote" });
  });

  it("applique les plafonds", () => {
    const tooLarge = { ok: false, code: "paste_too_large" };
    expect(parseTsv("a\tb\tc", { maxCells: 2, maxBytes: 100 })).toEqual(tooLarge);
    expect(parseTsv("éé", { maxCells: 10, maxBytes: 3 })).toEqual(tooLarge);
    expect(parseTsv("x\t".repeat(100_000))).toEqual(tooLarge);
    expect(parseTsv("x".repeat(5 * 1024 * 1024 + 1))).toEqual(tooLarge);
  });

  it("fait l'aller-retour sur des cellules difficiles (graine 42)", () => {
    const next = random(42);
    const pieces = ["a", "é", "🙂", " ", "\t", '"', "\r", "\n", "\r\n", "=", "'", ""];
    const cell = () => Array.from({ length: next(6) }, () => pieces[next(pieces.length)]).join("");
    for (let i = 0; i < 1000; i += 1) {
      const matrix = Array.from({ length: 1 + next(4) }, () =>
        Array.from({ length: 1 + next(4) }, cell),
      );
      expect(parseTsv(serializeTsv(matrix))).toEqual(ok(matrix));
    }
  });
});
