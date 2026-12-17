import { describe, expect, it } from "vitest";

import {
  addDecimals,
  canonicalDecimal,
  compareDecimals,
  formatDecimal,
  negateDecimal,
  parseDecimal,
  rescaleDecimal,
} from "@/components/data-table/core/decimal";
import type { Decimal } from "@/components/data-table/types";

import { random } from "./random";

function dec(text: string): Decimal {
  const result = parseDecimal(text);
  if (!result.ok) throw new Error(result.code);
  return result.value;
}

describe("décimal exact", () => {
  it.each(["", ".5", "5.", "1e3", "--1", "+1", "1,5", " 1", "abc", "NaN", "Infinity"])(
    "refuse « %s »",
    (text) => {
      expect(parseDecimal(text)).toEqual({ ok: false, code: "invalid_decimal" });
    },
  );

  it.each([
    ["12.50", "12.50"],
    ["007.10", "7.10"],
    ["-0", "0"],
    ["-0.00", "0.00"],
    ["-0.05", "-0.05"],
    ["12345678901234567890.12", "12345678901234567890.12"],
  ])("normalise %s en %s sans perdre de décimales", (input, output) => {
    expect(canonicalDecimal(input)).toEqual({ ok: true, value: output });
  });

  it("accepte 38 chiffres et refuse 39", () => {
    expect(parseDecimal("9".repeat(38)).ok).toBe(true);
    expect(parseDecimal("9".repeat(39))).toEqual({ ok: false, code: "decimal_too_long" });
    expect(parseDecimal("0".repeat(5000))).toEqual({ ok: false, code: "decimal_too_long" });
  });

  it("compare exactement, au-delà de 2^53", () => {
    expect(compareDecimals(dec("0.1"), dec("0.10"))).toBe(0);
    expect(compareDecimals(dec("9007199254740993"), dec("9007199254740992"))).toBe(1);
    expect(compareDecimals(dec("-2"), dec("1.5"))).toBe(-1);
  });

  it("additionne, change de signe et n'arrondit jamais à la mise à l'échelle", () => {
    expect(formatDecimal(addDecimals(dec("0.1"), dec("0.2")))).toBe("0.3");
    expect(formatDecimal(negateDecimal(dec("5.00")))).toBe("-5.00");
    expect(formatDecimal(rescaleDecimal(dec("1.5"), 3))).toBe("1.500");
    expect(formatDecimal(rescaleDecimal(dec("1.555"), 1))).toBe("1.555");
  });

  it("vérifie a + b - b = a et la cohérence de l'ordre (graine 20261216)", () => {
    const next = random(20261216);
    const digits = () => Array.from({ length: 1 + next(17) }, () => next(10).toString()).join("");
    const sample = () => {
      const fraction = next(2) === 0 ? "" : `.${digits().slice(0, 6)}`;
      return dec(`${next(2) === 0 ? "-" : ""}${digits()}${fraction}`);
    };
    for (let i = 0; i < 2000; i += 1) {
      const a = sample();
      const b = sample();
      const sum = addDecimals(a, b);
      expect(compareDecimals(addDecimals(sum, negateDecimal(b)), a)).toBe(0);
      expect(compareDecimals(sum, a)).toBe(compareDecimals(b, dec("0")));
      expect(compareDecimals(dec(formatDecimal(a)), a)).toBe(0);
    }
  });
});
