import { useState } from "react";

import { useSession } from "@/features/auth/session/context";
import { useOfflineMode } from "@/offline/context";

import { TEMPLATE_MODULE, type TemplateId } from "./api";

export function useImportAccess() {
  const session = useSession();
  const me = session.status === "authenticated" ? session.me : null;
  const { disconnected, unreachable } = useOfflineMode();
  const readOnly = me?.abonnement?.lecture_seule === true;
  const offline = disconnected || unreachable;
  const has = (permission: string) => me?.permissions.includes(permission) ?? false;
  return {
    entrepriseId: me?.entreprise?.id ?? "",
    offline,
    readOnly,
    /** Toute action qui change quelque chose est désactivée hors ligne et en lecture seule. */
    blocked: offline || readOnly,
    canImport: has("plateforme.import"),
    canView: (template: TemplateId) => has(`${TEMPLATE_MODULE[template]}.view`),
    canCreate: (template: TemplateId) => has(`${TEMPLATE_MODULE[template]}.create`),
  };
}

export const importKey = (entrepriseId: string, ...parts: readonly unknown[]) => ["imports", entrepriseId, ...parts] as const;

/** Pagination par curseur « après la ligne n » : une seule page en mémoire à l'écran, quel que soit le volume. */
export function useCursor() {
  const [stack, setStack] = useState<readonly number[]>([0]);
  return {
    after: stack[stack.length - 1] ?? 0,
    page: stack.length,
    next: (after: number) => {
      setStack((current) => [...current, after]);
    },
    previous: () => {
      setStack((current) => (current.length > 1 ? current.slice(0, -1) : current));
    },
    reset: () => {
      setStack([0]);
    },
  };
}
