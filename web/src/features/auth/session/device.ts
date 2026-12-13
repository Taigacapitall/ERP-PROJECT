const STORAGE_KEY = "vorpal.device";
const VALID = /^[A-Za-z0-9_-]{8,64}$/;

/**
 * Identifiant d'appareil (aléatoire, NON secret : le cookie reste l'unique justificatif). Gardé dans le
 * stockage local, qui peut être vide, plein ou interdit : l'accès est protégé, et sans stockage l'identifiant
 * n'est valable que pour cette connexion.
 */
export function getDeviceId(): string {
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (stored !== null && VALID.test(stored)) {
      return stored;
    }
    const created = crypto.randomUUID();
    window.localStorage.setItem(STORAGE_KEY, created);
    return created;
  } catch {
    return crypto.randomUUID();
  }
}
