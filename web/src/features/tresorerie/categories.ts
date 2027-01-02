export const OUT_CATEGORIES = [
  "fournisseur", "salaire", "loyer", "transport", "carburant", "electricite_eau",
  "communication", "impots_taxes", "frais_bancaires", "autre_depense",
] as const;
export const IN_CATEGORIES = ["apport", "solde_initial", "autre_recette"] as const;
export const ALL_CATEGORIES = [...OUT_CATEGORIES, ...IN_CATEGORIES, "encaissement_client", "transfert", "ecart_caisse"] as const;
export type Category = (typeof ALL_CATEGORIES)[number];
/** Types de justificatif acceptés (le serveur revérifie le contenu). */
export const ACCEPT = "application/pdf,image/png,image/jpeg";
export const ACCEPT_STATEMENT = ".csv,.xlsx,.xlsm";
