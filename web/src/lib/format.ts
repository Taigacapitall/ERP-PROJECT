// Formats par `Intl`. Les montants restent des chaînes décimales de bout en bout (contrat D3) :
// `Intl.NumberFormat` les met en forme sans passer par un flottant.
const DECIMAL = /^-?\d+(?:\.(\d+))?$/;
const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;
const HAS_OFFSET = /(?:Z|[+-]\d{2}:?\d{2})$/;

type Decimal = `${number}`;

export function formatMoney(amount: string, currency: string, locale: string): string {
  const match = DECIMAL.exec(amount);
  if (match === null) {
    throw new RangeError("invalid_decimal");
  }
  const base = new Intl.NumberFormat(locale, { style: "currency", currency });
  const received = match[1]?.length ?? 0;
  const usual = base.resolvedOptions().maximumFractionDigits ?? 0;
  // On n'arrondit jamais ce que le serveur a envoyé (R4 : l'arrondi est une règle métier).
  const formatter = new Intl.NumberFormat(locale, {
    style: "currency",
    currency,
    maximumFractionDigits: Math.max(usual, received),
  });
  return formatter.format(amount as Decimal);
}

/** Date ISO. Une date sans heure reste le même jour, quel que soit le fuseau du poste. */
export function formatDate(iso: string, locale: string): string {
  return new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    ...(DATE_ONLY.test(iso) ? { timeZone: "UTC" } : {}),
  }).format(parse(iso));
}

export function formatDateTime(iso: string, locale: string, timeZone?: string): string {
  return new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeStyle: "short",
    ...(timeZone === undefined ? {} : { timeZone }),
  }).format(parse(iso));
}

function parse(iso: string): Date {
  // L'API envoie de l'UTC : une heure sans décalage ne doit pas être lue en heure locale.
  const utc = DATE_ONLY.test(iso) || HAS_OFFSET.test(iso) ? iso : `${iso}Z`;
  const date = new Date(utc);
  if (Number.isNaN(date.getTime())) {
    throw new RangeError("invalid_date");
  }
  return date;
}
