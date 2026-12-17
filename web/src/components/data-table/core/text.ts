// Comparaisons de texte : casse et accents ignorés, par `Intl.Collator`.
import type { TableLanguage } from "../types";

const cache = new Map<string, Intl.Collator>();

function collator(language: TableLanguage, numeric: boolean): Intl.Collator {
  const key = `${language} ${numeric.toString()}`;
  let found = cache.get(key);
  if (found === undefined) {
    found = new Intl.Collator(language, { numeric, sensitivity: "base" });
    cache.set(key, found);
  }
  return found;
}

/** Ordre naturel : `FA-9` avant `FA-10`. */
export function compareText(a: string, b: string, language: TableLanguage): number {
  return collator(language, true).compare(a, b);
}

/** Égalité stricte sur les chiffres : `007` n'est pas `7`. */
export function sameText(a: string, b: string, language: TableLanguage): boolean {
  return collator(language, false).compare(a, b) === 0;
}

const characters = (text: string) => Array.from(text.normalize());

export function startsWithText(text: string, start: string, language: TableLanguage): boolean {
  const head = characters(text).slice(0, characters(start).length).join("");
  return sameText(head, start, language);
}

export function containsText(text: string, part: string, language: TableLanguage): boolean {
  const whole = characters(text);
  const size = characters(part).length;
  for (let from = 0; from + size <= whole.length; from += 1) {
    if (sameText(whole.slice(from, from + size).join(""), part, language)) return true;
  }
  return false;
}
