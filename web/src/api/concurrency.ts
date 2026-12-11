// Concurrence optimiste et idempotence (contrat D3).
const ETAG = /^"v([1-9]\d*)"$/;

export function versionFromEtag(etag: string | null): number | null {
  const match = etag === null ? null : ETAG.exec(etag);
  return match ? Number(match[1]) : null;
}

export function ifMatchHeaders(version: number): Record<string, string> {
  if (!Number.isInteger(version) || version < 1) {
    throw new RangeError("invalid_version");
  }
  return { "If-Match": `"v${String(version)}"` };
}

/**
 * Clé d'idempotence : à générer UNE fois par intention de l'utilisateur, puis à réutiliser pour
 * chaque nouvel essai de la même création.
 */
export function idempotencyHeaders(key: string): Record<string, string> {
  return { "Idempotency-Key": key };
}

export function newIdempotencyKey(): string {
  return crypto.randomUUID();
}
