import { useTranslation } from "react-i18next";

import { useSession } from "@/features/auth/session/context";
import { cn } from "@/lib/utils";
import { formatMoney } from "@/lib/format";

export function useAccountingAccess() {
  const session = useSession();
  const me = session.status === "authenticated" ? session.me : null;
  const readOnly = me?.abonnement?.lecture_seule === true;
  const can = (permission: string) => !readOnly && (me?.permissions.includes(permission) ?? false);
  return {
    entrepriseId: me?.entreprise?.id ?? "",
    canPost: can("compta.post"),
    canAdmin: can("compta.admin"),
  };
}

/** Clé de cache toujours préfixée par l'entreprise de la session. */
export const accountingKey = (entrepriseId: string, ...parts: readonly unknown[]) =>
  ["accounting", entrepriseId, ...parts] as const;

export function useMoney() {
  const { i18n } = useTranslation();
  return (amount: string, currency: string) => formatMoney(amount, currency, i18n.language);
}

export const cell = cn("border-t border-bordure-champ px-3 py-2");
export const amountCell = cn("border-t border-bordure-champ px-3 py-2 text-right tabular-nums");
