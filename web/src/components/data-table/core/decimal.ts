// Décimal exact en `BigInt` : l'argent ne passe jamais par un flottant et n'est jamais arrondi (R4).
import type { Decimal, Result } from "../types";

import { fail, ok } from "./result";

export const MAX_DECIMAL_DIGITS = 38;
// Borne la longueur lue avant toute analyse (zéros de tête compris).
const MAX_TEXT_LENGTH = 100;
const CANONICAL = /^(-?)(\d+)(?:\.(\d+))?$/;

export function parseDecimal(text: string): Result<Decimal> {
  if (text.length > MAX_TEXT_LENGTH) return fail("decimal_too_long");
  const match = CANONICAL.exec(text);
  if (match === null) return fail("invalid_decimal");
  const [, sign = "", integer = "", fraction = ""] = match;
  const digits = integer.replace(/^0+/, "").length + fraction.length;
  if (digits > MAX_DECIMAL_DIGITS) return fail("decimal_too_long");
  return ok({ units: BigInt(`${sign}${integer}${fraction}`), scale: fraction.length });
}

export function formatDecimal({ units, scale }: Decimal): string {
  const sign = units < 0n ? "-" : "";
  const digits = (units < 0n ? -units : units).toString().padStart(scale + 1, "0");
  if (scale === 0) return `${sign}${digits}`;
  return `${sign}${digits.slice(0, -scale)}.${digits.slice(-scale)}`;
}

export function canonicalDecimal(text: string): Result<string> {
  const parsed = parseDecimal(text);
  return parsed.ok ? ok(formatDecimal(parsed.value)) : parsed;
}

/** Ajoute des décimales nulles ; n'en retire jamais. */
export function rescaleDecimal(value: Decimal, scale: number): Decimal {
  if (scale <= value.scale) return value;
  return { units: value.units * 10n ** BigInt(scale - value.scale), scale };
}

export function compareDecimals(a: Decimal, b: Decimal): -1 | 0 | 1 {
  const left = rescaleDecimal(a, b.scale).units;
  const right = rescaleDecimal(b, a.scale).units;
  if (left === right) return 0;
  return left < right ? -1 : 1;
}

export function addDecimals(a: Decimal, b: Decimal): Decimal {
  const left = rescaleDecimal(a, b.scale);
  const right = rescaleDecimal(b, a.scale);
  return { units: left.units + right.units, scale: left.scale };
}

export function negateDecimal({ units, scale }: Decimal): Decimal {
  return { units: -units, scale };
}
