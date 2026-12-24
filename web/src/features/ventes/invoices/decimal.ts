const DECIMAL = /^-?\d+(?:\.(\d+))?$/;

/** Mise en forme d'un décimal reçu (quantité, taux) : sans flottant ni arrondi ; illisible = rendu tel quel. */
export function formatQuantity(value: string, locale: string): string {
  const match = DECIMAL.exec(value);
  if (match === null) return value;
  const formatter = new Intl.NumberFormat(locale, { maximumFractionDigits: match[1]?.length ?? 0 });
  return formatter.format(value as `${number}`);
}
