import type { ParseKeys } from "i18next";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";
import { translateError } from "@/i18n/apiErrors";

/** Clé de traduction du module : union assez petite pour que `t` la vérifie. */
export type VentesTextKey =
  | Exclude<Extract<ParseKeys, `ventes.${string}`>, `ventes.${"customers" | "payments" | "invoices" | "invoiceForm" | "unpaid"}.${string}`>
  | Extract<ParseKeys, `ventes.${string}.empty.${string}`>;

export function ListLoading() {
  const { t } = useTranslation();
  return (
    <p role="status" className="text-t-corps text-texte-secondaire">
      {t("ventes.list.loading")}
    </p>
  );
}

export function ListEmpty(props: { readonly titleKey: VentesTextKey; readonly bodyKey: VentesTextKey; readonly action?: ReactNode }) {
  const { t } = useTranslation();
  return (
    <div className="flex flex-col items-start gap-2">
      <p className="font-titre text-t-h2 text-titre">{t(props.titleKey)}</p>
      <p className="text-t-corps text-texte-secondaire">{t(props.bodyKey)}</p>
      {props.action}
    </div>
  );
}

export function ListError({ error, onRetry }: { readonly error: unknown; readonly onRetry: () => void }) {
  const { t } = useTranslation();
  const { message, reference } = translateError(error, t);
  return (
    <div role="alert" className="flex flex-col items-start gap-2 text-t-corps text-titre">
      <p>{t("ventes.list.error")}</p>
      <p>{message}</p>
      {reference !== null && <p className="text-t-legende">{reference}</p>}
      <Button variant="contour" onClick={onRetry}>
        {t("ventes.list.retry")}
      </Button>
    </div>
  );
}
