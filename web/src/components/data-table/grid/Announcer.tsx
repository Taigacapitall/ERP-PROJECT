import { useTranslation } from "react-i18next";

/** Dernier changement de tri ou de filtre, annoncé aux lecteurs d'écran avec le nombre de lignes. */
export type Change =
  | { readonly kind: "sort"; readonly column: string; readonly direction: "asc" | "desc" | null; readonly mixed: boolean }
  | { readonly kind: "filter"; readonly column: string }
  | { readonly kind: "cleared" };

export function Announcer({ change, count }: { readonly change: Change | null; readonly count: string }) {
  const { t } = useTranslation();
  const lines: string[] = [];
  if (change?.kind === "sort") {
    if (change.direction === "asc") lines.push(t("dataTable.sort.ascending", { column: change.column }));
    else if (change.direction === "desc") lines.push(t("dataTable.sort.descending", { column: change.column }));
    else lines.push(t("dataTable.sort.none", { column: change.column }));
    if (change.mixed) lines.push(t("dataTable.sort.mixedCurrencies", { column: change.column }));
  } else if (change?.kind === "filter") {
    lines.push(t("dataTable.filter.applied", { column: change.column }));
  } else if (change?.kind === "cleared") {
    lines.push(t("dataTable.filter.cleared"));
  }
  if (change !== null) lines.push(t("dataTable.footer.displayed", { rows: count }));
  return (
    <div role="status" aria-live="polite" className="sr-only">
      {lines.join(" ")}
    </div>
  );
}
