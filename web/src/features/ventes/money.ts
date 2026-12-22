const ZERO = /^-?0+(?:\.0+)?$/;

/** Test d'écriture sur la chaîne décimale reçue du serveur ; aucune conversion, aucun calcul. */
export function isZeroAmount(value: string): boolean {
  return ZERO.test(value);
}
