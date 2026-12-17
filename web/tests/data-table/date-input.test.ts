import { afterEach, describe, expect, it } from "vitest";

import { dateForLanguage, isoDay, parseDate } from "@/components/data-table/core/date-input";

const ok = (value: string) => ({ ok: true, value });
const refused = (code: string) => ({ ok: false, code });
const initialZone = process.env.TZ;

afterEach(() => {
  if (initialZone === undefined) delete process.env.TZ;
  else process.env.TZ = initialZone;
});

describe.each(["Pacific/Kiritimati", "Pacific/Pago_Pago"])("dates-jour sous %s", (zone) => {
  it("ne bougent pas", () => {
    process.env.TZ = zone;
    expect(parseDate("16/12/2026", "fr")).toEqual(ok("2026-12-16"));
    expect(parseDate("12/16/2026", "en")).toEqual(ok("2026-12-16"));
    expect(parseDate("2026-01-01", "fr")).toEqual(ok("2026-01-01"));
    expect(dateForLanguage("2026-12-31", "fr")).toBe("31/12/2026");
    expect(dateForLanguage("2026-12-31", "en")).toBe("12/31/2026");
    expect(isoDay("2026-12-31T23:59:59Z")).toEqual(ok("2026-12-31"));
  });
});

describe("saisie des dates", () => {
  it.each(["31/02/2026", "29/02/2026", "29/02/2100", "00/01/2026", "1/13/2026", "2026-02-30"])(
    "refuse la date impossible %s",
    (input) => {
      expect(parseDate(input, "fr")).toEqual(refused("invalid_date"));
    },
  );

  it("accepte le 29 février bissextile et les séparateurs cohérents", () => {
    expect(parseDate("29/02/2028", "fr")).toEqual(ok("2028-02-29"));
    expect(parseDate("29.2.2000", "fr")).toEqual(ok("2000-02-29"));
    expect(parseDate("1-2-2026", "fr")).toEqual(ok("2026-02-01"));
    expect(parseDate("1/2-2026", "fr")).toEqual(refused("invalid_date"));
  });

  it("refuse une année sur deux chiffres", () => {
    expect(parseDate("16/12/26", "fr")).toEqual(refused("two_digit_year"));
  });

  it("refuse une heure avec un décalage qui pourrait changer le jour", () => {
    expect(isoDay("2026-12-31T23:00:00+02:00")).toEqual(refused("invalid_date"));
    expect(isoDay("hier")).toEqual(refused("invalid_date"));
  });
});
