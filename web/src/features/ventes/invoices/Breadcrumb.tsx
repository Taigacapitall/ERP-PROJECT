import { useTranslation } from "react-i18next";

/** Fil d'Ariane « Ventes › écran » de la maquette 2. */
export function Breadcrumb({ current }: { readonly current: string }) {
  const { t } = useTranslation();
  return (
    <nav aria-label={t("ventes.invoices.breadcrumb.label")} className="text-t-legende text-texte-secondaire">
      <ol className="flex gap-2">
        <li>{t("ventes.invoices.breadcrumb.module")}</li>
        <li aria-hidden="true">{t("ventes.invoices.breadcrumb.separator")}</li>
        <li aria-current="page">{current}</li>
      </ol>
    </nav>
  );
}
