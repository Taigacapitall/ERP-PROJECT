// Dates-jour : de simples triplets année-mois-jour, jamais lues en heure locale.
import type { Result, TableLanguage } from "../types";

import { fail, ok } from "./result";

const ISO = /^(\d{4})-(\d{2})-(\d{2})$/;
const LOCAL = /^(\d{1,2})([/. -])(\d{1,2})\2(\d{2}|\d{4})$/;
// L'API envoie de l'UTC : tout autre décalage pourrait désigner un autre jour.
const UTC_TIMESTAMP = /^(\d{4}-\d{2}-\d{2})(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|\+00:00)?)?$/;

function daysIn(year: number, month: number): number {
  if (month === 2) return year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0) ? 29 : 28;
  return [4, 6, 9, 11].includes(month) ? 30 : 31;
}

export function isIsoDate(value: string): boolean {
  const match = ISO.exec(value);
  if (match === null) return false;
  const [year, month, day] = [Number(match[1]), Number(match[2]), Number(match[3])];
  return year >= 1 && month >= 1 && month <= 12 && day >= 1 && day <= daysIn(year, month);
}

const order = new Map<TableLanguage, boolean>();

/** Vrai si la langue écrit le mois avant le jour. */
function monthFirst(language: TableLanguage): boolean {
  const known = order.get(language);
  if (known !== undefined) return known;
  const types = new Intl.DateTimeFormat(language, {
    timeZone: "UTC",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  })
    .formatToParts(Date.UTC(2006, 0, 2))
    .map((part) => part.type);
  const first = types.indexOf("month") < types.indexOf("day");
  order.set(language, first);
  return first;
}

export function parseDate(input: string, language: TableLanguage): Result<string> {
  const text = input.trim();
  if (ISO.test(text)) return isIsoDate(text) ? ok(text) : fail("invalid_date");
  const match = LOCAL.exec(text);
  if (match === null) return fail("invalid_date");
  const [, first = "", , second = "", year = ""] = match;
  if (year.length === 2) return fail("two_digit_year");
  const [month, day] = monthFirst(language) ? [first, second] : [second, first];
  const iso = `${year}-${month.padStart(2, "0")}-${day.padStart(2, "0")}`;
  return isIsoDate(iso) ? ok(iso) : fail("invalid_date");
}

/** ISO -> `jj/mm/aaaa` ou `mm/jj/aaaa`. Une valeur qui n'est pas une date ISO est rendue telle quelle. */
export function dateForLanguage(iso: string, language: TableLanguage): string {
  if (!isIsoDate(iso)) return iso;
  const [year = "", month = "", day = ""] = iso.split("-");
  return (monthFirst(language) ? [month, day, year] : [day, month, year]).join("/");
}

/** Jour d'une date ISO ou d'un horodatage UTC. */
export function isoDay(value: string): Result<string> {
  const day = UTC_TIMESTAMP.exec(value)?.[1];
  return day !== undefined && isIsoDate(day) ? ok(day) : fail("invalid_date");
}
