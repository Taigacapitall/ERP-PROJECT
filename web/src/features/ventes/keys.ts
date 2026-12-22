/** Clé de cache toujours préfixée par l'entreprise de la session (C-12). */
export function ventesKey(entrepriseId: string, ...parts: readonly unknown[]): readonly unknown[] {
  return ["ventes", entrepriseId, ...parts];
}
