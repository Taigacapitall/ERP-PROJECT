import { useTranslation } from "react-i18next";

import { useVentesAccess } from "../hooks/useVentesAccess";

export function ReadOnlyBanner() {
  const { t } = useTranslation();
  const { readOnly } = useVentesAccess();
  if (!readOnly) return null;
  return (
    <p role="status" className="rounded-pilule border border-titre bg-surface px-4 py-2 text-t-corps text-titre">
      {t("ventes.readOnly.banner")}
    </p>
  );
}
