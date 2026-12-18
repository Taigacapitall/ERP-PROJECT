import { cn } from "@/lib/utils";

export const OVERLAY = cn("fixed inset-0 z-40 bg-noir-vorpal/40");
export const PANEL = cn(
  "fixed top-1/2 left-1/2 z-50 flex max-h-[85vh] w-96 max-w-[90vw] -translate-x-1/2 -translate-y-1/2 flex-col gap-3 overflow-y-auto rounded-carte bg-surface p-4 text-texte shadow-carte",
);
export const TITLE = cn("font-titre text-t-sous-titre text-titre");
export const FIELD = cn("w-full rounded-champ border border-bordure-champ bg-surface px-3 py-1.5 text-t-corps text-texte");
export const BUTTON = cn(
  "inline-flex cursor-pointer items-center justify-center rounded-pilule border border-bordure-champ bg-surface px-4 py-1.5 text-t-corps text-titre hover:bg-entete-tableau",
);
export const PRIMARY = cn("inline-flex cursor-pointer items-center justify-center rounded-pilule bg-accent-fond px-4 py-1.5 text-t-corps text-accent-texte");
