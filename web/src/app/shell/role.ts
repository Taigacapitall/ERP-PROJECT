import type { TFunction } from "i18next";

const KNOWN_ROLES = new Set([
  "proprietaire",
  "administrateur",
  "comptable",
  "vendeur",
  "acheteur",
  "magasinier",
  "lecteur",
]);

/**
 * Le serveur rend le rôle sous forme de CODE : on le traduit. Un code inconnu (rôle propre à une entreprise)
 * reçoit un repli lisible (« responsable_stock » donne « Responsable stock ») ; le code brut n'est jamais affiché.
 */
export function roleLabel(code: string | null, t: TFunction): string {
  if (code === null || code.trim() === "") {
    return "";
  }
  if (KNOWN_ROLES.has(code)) {
    return t(`shell.roles.${code as "proprietaire"}`);
  }
  const words = code.replace(/[_\-.]+/g, " ").trim();
  return words.charAt(0).toLocaleUpperCase() + words.slice(1);
}
