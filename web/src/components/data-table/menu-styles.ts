import { cn } from "@/lib/utils";

// Styles partagés des menus de la barre du tableau (jetons seulement, comme `grid/dialog-styles.ts`).
export const PILL = cn(
  "inline-flex min-h-8 cursor-pointer items-center gap-2 rounded-pilule border border-bordure-champ bg-surface px-3 py-1 text-t-legende text-titre hover:bg-entete-tableau disabled:cursor-not-allowed disabled:opacity-50",
);
export const MENU = cn("z-50 min-w-64 max-w-[90vw] rounded-carte border border-filet bg-surface p-1 shadow-carte");
export const ENTRY = cn(
  "flex min-h-9 cursor-pointer items-center gap-2 rounded-champ px-3 text-t-tableau text-texte outline-none data-[highlighted]:bg-entete-tableau data-[disabled]:cursor-not-allowed data-[disabled]:text-legende",
);
export const LABEL = cn("px-3 py-1 text-t-legende text-texte-secondaire");
export const NOTE = cn("px-3 py-1 text-t-legende text-texte-secondaire");
/** Aligne un menu sur le bord gauche de son bouton (constante : le détecteur de chaînes refuse un littéral en attribut). */
export const ALIGN = "start";
