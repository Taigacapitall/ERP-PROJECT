import { useSession } from "@/features/auth/session/context";

export type VentesPermission = "ventes.view" | "ventes.create" | "ventes.confirm" | "ventes.admin";

export interface VentesAccess {
  readonly can: (permission: VentesPermission) => boolean;
  readonly readOnly: boolean;
  readonly readOnlyReasonKey: "ventes.readOnly.reason" | null;
  readonly entrepriseId: string;
  readonly utilisateurId: string;
}

/** Confort d'affichage seulement (C-9, C-10) : le serveur refuse de toute façon. */
export function useVentesAccess(): VentesAccess {
  const session = useSession();
  const me = session.status === "authenticated" ? session.me : null;
  const readOnly = me?.abonnement?.lecture_seule === true;
  return {
    can: (permission) => me?.permissions.includes(permission) ?? false,
    readOnly,
    readOnlyReasonKey: readOnly ? "ventes.readOnly.reason" : null,
    entrepriseId: me?.entreprise?.id ?? "",
    utilisateurId: me?.utilisateur.id ?? "",
  };
}
