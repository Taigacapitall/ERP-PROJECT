// Texte saisi ou collé -> décimal canonique. Refuser plutôt que deviner : un doute donne un code.
import type { DecimalSeparator, Result, TableLanguage } from "../types";

import { canonicalDecimal } from "./decimal";
import { fail, ok } from "./result";

const MAX_INPUT_LENGTH = 100;
const CURRENCY_CODE = /^[A-Z]{3}$/;
const PREFIX = /^[^\d\-.,]+/u;
const SUFFIX = /[^\d.,]+$/u;
const CURRENCY_SIGN = /\p{Sc}/u;
// Devises dont les symboles écrits en lettres (`FC`…) doivent être reconnus comme étrangers.
const LOCAL_CURRENCIES = ["USD", "CDF"] as const;
const THOUSANDS_SPACES = /[ \u00a0\u202f\u2009]/g;

const NUMBER = {
  fr: /^(?:\d+|[1-9]\d{0,2}(?:[ \u00a0\u202f\u2009]\d{3})+)(?:,\d+)?$/,
  en: /^(?:\d+|[1-9]\d{0,2}(?:,\d{3})+)(?:\.\d+)?$/,
} as const;
/** Écriture plausible de l'autre langue : on ne tranche pas. */
const AMBIGUOUS = {
  fr: /^(?:\d+\.\d+|\d{1,3}(?:\.\d{3})+(?:,\d+)?)$/,
  en: /^\d+,\d+$/,
} as const;

const symbolCache = new Map<string, ReadonlySet<string>>();

/** Code et symboles d'une devise, tels qu'`Intl` les écrit (langue de l'interface et `fr-CD`). */
function currencyTokens(currency: string, language: TableLanguage): ReadonlySet<string> {
  const key = `${language} ${currency}`;
  const known = symbolCache.get(key);
  if (known !== undefined) return known;
  const tokens = new Set([currency]);
  for (const locale of [language, "fr-CD"]) {
    for (const currencyDisplay of ["symbol", "narrowSymbol"] as const) {
      const parts = new Intl.NumberFormat(locale, {
        style: "currency",
        currency,
        currencyDisplay,
      }).formatToParts(1n);
      const symbol = parts.find((part) => part.type === "currency");
      if (symbol !== undefined) tokens.add(symbol.value.toUpperCase());
    }
  }
  symbolCache.set(key, tokens);
  return tokens;
}

function isForeignCurrency(token: string, language: TableLanguage): boolean {
  if (CURRENCY_SIGN.test(token)) return true;
  if (CURRENCY_CODE.test(token) && Intl.supportedValuesOf("currency").includes(token)) return true;
  return LOCAL_CURRENCIES.some((code) => currencyTokens(code, language).has(token));
}

interface Parts {
  readonly negative: boolean;
  readonly body: string;
  readonly affixes: readonly string[];
}

function split(input: string): Parts {
  let negative = false;
  let body = input.trim();
  const affixes: string[] = [];
  const takeSign = () => {
    if (!negative && body.startsWith("-")) {
      negative = true;
      body = body.slice(1).trimStart();
    }
  };
  takeSign();
  const prefix = PREFIX.exec(body)?.[0];
  if (prefix !== undefined) {
    affixes.push(prefix.trim());
    body = body.slice(prefix.length);
    takeSign();
  }
  const suffix = SUFFIX.exec(body)?.[0];
  if (suffix !== undefined) {
    affixes.push(suffix.trim());
    body = body.slice(0, -suffix.length);
  }
  return { negative, body, affixes };
}

export function parseAmount(
  input: string,
  options: { readonly language: TableLanguage; readonly currency: string | null },
): Result<string> {
  const { language, currency } = options;
  if (input.length > MAX_INPUT_LENGTH) return fail("decimal_too_long");
  const { negative, body, affixes } = split(input);
  const [affix, second] = affixes;
  if (second !== undefined) return fail("invalid_decimal");
  if (affix !== undefined) {
    const token = affix.toUpperCase();
    const own = currency !== null && CURRENCY_CODE.test(currency);
    if (!own || !currencyTokens(currency, language).has(token)) {
      if (!isForeignCurrency(token, language)) return fail("invalid_decimal");
      return fail(own ? "currency_mismatch" : "missing_currency");
    }
  }
  if (!NUMBER[language].test(body)) {
    return fail(AMBIGUOUS[language].test(body) ? "ambiguous_decimal" : "invalid_decimal");
  }
  const plain =
    language === "fr"
      ? body.replace(THOUSANDS_SPACES, "").replace(",", ".")
      : body.replaceAll(",", "");
  const result = canonicalDecimal(`${negative ? "-" : ""}${plain}`);
  return result.ok ? ok(result.value) : result;
}

/** Séparateur décimal par défaut d'une langue d'interface. */
export function defaultDecimalSeparator(language: TableLanguage): DecimalSeparator {
  return language === "fr" ? "," : ".";
}

/**
 * Décimal canonique -> texte de saisie ou de copie : sans symbole ni séparateur de milliers.
 * `separator` est le point de changement (E7a-2) ; absent, il suit la langue.
 */
export function amountForLanguage(
  canonical: string,
  language: TableLanguage,
  separator: DecimalSeparator = defaultDecimalSeparator(language),
): string {
  return canonical.replace(".", separator);
}
