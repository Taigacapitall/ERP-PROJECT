import { describe, expect, it } from "vitest";

import { formatDate, formatDateTime, formatMoney } from "@/lib/format";

const spaces = (text: string) => text.replace(/\s/g, " ");

describe("formats Intl", () => {
  it("formate un montant selon la langue", () => {
    expect(spaces(formatMoney("1234567.50", "USD", "fr"))).toBe("1 234 567,50 $US");
    expect(formatMoney("1234567.50", "USD", "en")).toBe("$1,234,567.50");
  });

  it("ne perd aucune précision et n'arrondit pas", () => {
    expect(formatMoney("12345678901234567890.12", "USD", "en")).toBe(
      "$12,345,678,901,234,567,890.12",
    );
    expect(formatMoney("0.125", "USD", "en")).toBe("$0.125");
    expect(formatMoney("-5", "USD", "en")).toBe("-$5.00");
  });

  it("refuse ce qui n'est pas une chaîne décimale", () => {
    for (const bad of ["", "1e3", "1,5", " 1", "NaN", "Infinity"]) {
      expect(() => formatMoney(bad, "USD", "fr"), bad).toThrow(RangeError);
    }
  });

  it("ne décale pas une date sans heure", () => {
    expect(formatDate("2026-12-10", "en")).toBe("Dec 10, 2026");
    expect(() => formatDate("hier", "en")).toThrow(RangeError);
  });

  it("lit en UTC une heure envoyée sans décalage", () => {
    const withZ = formatDateTime("2026-12-10T14:30:00Z", "fr", "Africa/Lubumbashi");
    expect(withZ).toContain("16:30");
    expect(formatDateTime("2026-12-10T14:30:00", "fr", "Africa/Lubumbashi")).toBe(withZ);
  });
});
