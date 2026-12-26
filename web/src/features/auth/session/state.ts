import type { components } from "@/api/schema";

export type Me = components["schemas"]["MeOut"];
export type SessionOut = components["schemas"]["SessionOut"];

/** Pourquoi on est déconnecté : choisit le message affiché sur l'écran de connexion. */
export type AnonymousReason = "none" | "expired" | "passwordChanged";

export type SessionState =
  | { readonly status: "anonymous"; readonly reason: AnonymousReason }
  | {
      readonly status: "authenticated";
      readonly me: Me;
      /** J1 : session ouverte hors ligne d'après l'instantané local (lecture seule). */
      readonly offline?: { readonly verifiedAt: number };
    };

/** Clé unique de la session dans le cache de requêtes : tout le reste du cache se vide quand elle change. */
export const SESSION_KEY = ["session"] as const;


export type SessionPage = "app" | "password" | "company";

export type Gate =
  | { readonly kind: "allow" }
  | { readonly kind: "redirect"; readonly to: string }
  | { readonly kind: "enroll" };

export const PATHS = {
  login: "/connexion",
  password: "/mot-de-passe",
  company: "/entreprise",
  home: "/",
} as const;

/**
 * Où la session (déjà ouverte) a le droit d'aller. Le front ne décide aucune règle : il applique les
 * indicateurs du serveur (`must_change_password`, entreprise de la session, `must_enroll_2fa`).
 * Réutilisé tel quel par la coquille (E3) : toute route authentifiée passe par `RequireSession`.
 */
export function resolveGate(me: Me, page: SessionPage): Gate {
  if (me.must_change_password) {
    return page === "password" ? { kind: "allow" } : { kind: "redirect", to: PATHS.password };
  }
  if (page === "password") {
    return { kind: "allow" };
  }
  if (me.entreprise === null) {
    return page === "company" ? { kind: "allow" } : { kind: "redirect", to: PATHS.company };
  }
  if (page === "company") {
    return { kind: "allow" };
  }
  return me.must_enroll_2fa ? { kind: "enroll" } : { kind: "allow" };
}
