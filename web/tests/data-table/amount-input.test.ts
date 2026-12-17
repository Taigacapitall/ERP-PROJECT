import { describe, expect, it } from "vitest";

import { amountForLanguage, parseAmount } from "@/components/data-table/core/amount-input";
import type { TableLanguage } from "@/components/data-table/types";

import { random } from "./random";

const read = (input: string, language: TableLanguage = "fr", currency: string | null = "USD") =>
  parseAmount(input, { language, currency });
const ok = (value: string) => ({ ok: true, value });
const refused = (code: string) => ({ ok: false, code });

describe("saisie des montants", () => {
  it.each([" ", "\u00a0", "\u202f", "\u2009"])("accepte les milliers séparés par %j", (space) => {
    expect(read(`1${space}234${space}567,50`)).toEqual(ok("1234567.50"));
  });

  it("lit le français et l'anglais", () => {
    expect(read("-5,00")).toEqual(ok("-5.00"));
    expect(read("1240,00")).toEqual(ok("1240.00"));
    expect(read("1,234,567.50", "en")).toEqual(ok("1234567.50"));
    expect(read("1,234", "en")).toEqual(ok("1234"));
  });

  it.each(["1.234", "1240.50", "1.234,56"])("français : « %s » est ambigu", (input) => {
    expect(read(input)).toEqual(refused("ambiguous_decimal"));
  });

  it("anglais : une virgule qui ressemble à une décimale est ambiguë", () => {
    expect(read("1,5", "en")).toEqual(refused("ambiguous_decimal"));
    expect(read("0,001", "en")).toEqual(refused("ambiguous_decimal"));
  });

  it.each(["1,2,3", "12 34", "1 23,4", "1e3", "abc", "(5)", "5-", "+5", "", "1..2", "$ 5 $"])(
    "refuse « %s »",
    (input) => {
      expect(read(input)).toEqual(refused("invalid_decimal"));
    },
  );

  it("tolère la devise de la ligne, en symbole ou en code", () => {
    expect(read("1 000 $US")).toEqual(ok("1000"));
    expect(read("-5,00 USD")).toEqual(ok("-5.00"));
    expect(read("-$5.00", "en")).toEqual(ok("-5.00"));
    expect(read("$-5.00", "en")).toEqual(ok("-5.00"));
    expect(read("1 000 FC", "fr", "CDF")).toEqual(ok("1000"));
    expect(read("CDF 1,000.50", "en", "CDF")).toEqual(ok("1000.50"));
  });

  it("refuse une autre devise", () => {
    expect(read("1 000 FC")).toEqual(refused("currency_mismatch"));
    expect(read("5 €")).toEqual(refused("currency_mismatch"));
    expect(read("5 EUR", "fr", "CDF")).toEqual(refused("currency_mismatch"));
    expect(read("$5", "en", "CDF")).toEqual(refused("currency_mismatch"));
  });

  it("refuse une devise écrite sur une ligne qui n'en a pas", () => {
    expect(read("5 USD", "fr", null)).toEqual(refused("missing_currency"));
    expect(read("5", "fr", null)).toEqual(ok("5"));
  });

  it("fait l'aller-retour texte et canonique (graine 7)", () => {
    const next = random(7);
    for (let i = 0; i < 500; i += 1) {
      const cents = next(100).toString().padStart(2, "0");
      const amount = `${next(2) === 0 ? "-" : ""}${(1 + next(2_000_000_000)).toString()}.${cents}`;
      for (const language of ["fr", "en"] as const) {
        expect(read(amountForLanguage(amount, language), language)).toEqual(ok(amount));
      }
    }
  });
});
