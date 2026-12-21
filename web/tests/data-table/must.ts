/** Valeur attendue présente, sinon échec explicite (le lint interdit l'assertion non nulle `!`). */
export function must<T>(value: T | null | undefined, what = "valeur attendue"): T {
  if (value === null || value === undefined) throw new Error(`${what} absente`);
  return value;
}
