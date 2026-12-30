import { useQueryClient } from "@tanstack/react-query";

import { useSession } from "@/features/auth/session/context";
import { cn } from "@/lib/utils";

export function useStockAccess() {
  const session = useSession();
  const me = session.status === "authenticated" ? session.me : null;
  const readOnly = me?.abonnement?.lecture_seule === true;
  const can = (permission: string) => !readOnly && (me?.permissions.includes(permission) ?? false);
  return {
    entrepriseId: me?.entreprise?.id ?? "",
    canCreate: can("stock.create"),
    canCount: can("stock.inventory"),
    canAdmin: can("stock.admin"),
  };
}

/** Clé de cache toujours préfixée par l'entreprise de la session. */
export const stockKey = (entrepriseId: string, ...parts: readonly unknown[]) => ["stock", entrepriseId, ...parts] as const;

export function useRefresh() {
  const client = useQueryClient();
  const { entrepriseId } = useStockAccess();
  return () => void client.invalidateQueries({ queryKey: stockKey(entrepriseId) });
}

export const cell = cn("border-t border-bordure-champ px-3 py-2");
export const amountCell = cn("border-t border-bordure-champ px-3 py-2 text-right tabular-nums");

/** Saisie « 1,5 » acceptée ; le serveur attend un point. */
export const decimal = (value: string) => value.trim().replace(",", ".");

export function today(): string {
  const now = new Date();
  const two = (value: number) => String(value).padStart(2, "0");
  return `${String(now.getFullYear())}-${two(now.getMonth() + 1)}-${two(now.getDate())}`;
}
